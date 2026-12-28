"""A class nested in a class template, as each header backend measures it.

``Host<int>::Rec`` is a concrete class: clang's backend took it for a part of
the pattern and gave it no layout, so a member that padding absorbs read as a
break. The oracle is the compiler's ``sizeof`` and ``offsetof``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.compare.measured_patterns import pattern_needed
from abicheck.extract.headers.clang.lazy_members import LazyMembers
from abicheck.header_only_dump import build_header_only_snapshot
from abicheck.model import AbiSnapshot, AccessLevel, RecordType, TypeField
from abicheck.model.fact import replace_with_fact_sync
from tests.test_source_names_integration import build, compare

_LAYOUT_BREAKS = {
    "type_size_changed",
    "type_field_offset_changed",
    "type_field_added",
    "type_field_removed",
    "type_alignment_changed",
}

#: The class around ``Rec``, and how a function outside names it.
HOSTS = {
    "member": ("template <class T> struct Host {{ {rec} }};", "Host<int>::Rec"),
    "twice": (
        "template <class T> struct Host {{ struct In {{ {rec} }}; }};",
        "Host<int>::In::Rec",
    ),
    "in_namespace": (
        "namespace ns {{ template <class T> struct Host {{ {rec} }}; }}",
        "ns::Host<int>::Rec",
    ),
    "template_in_template": (
        "template <class T> struct Out {{ template <class U> struct Host "
        "{{ {rec} }}; }};",
        "Out<int>::Host<char>::Rec",
    ),
}
#: New members, and whether every old one stays where it was.
EDITS = {
    "absorbed": "struct Rec { long a; char b; short extra; int value; };",
    "shifted": "struct Rec { long a; char b; long extra; int value; };",
}
_OLD = "struct Rec { long a; char b; int value; };"


def _layout(where: Path, spelling: str) -> str:
    (where / "probe.cpp").write_text(
        '#include "api.h"\n#include <cstddef>\n#include <cstdio>\n'
        f"using X = {spelling};\nint main() "
        '{ std::printf("%zu %zu", sizeof(X), offsetof(X, value)); }\n'
    )
    exe = where / "probe"
    subprocess.run(["g++", str(where / "probe.cpp"), "-o", str(exe)], check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True).stdout


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", EDITS)
@pytest.mark.parametrize("host", HOSTS)
def test_a_nested_class_is_judged_by_its_layout(
    tmp_path: Path, host: str, edit: str, frontend: str
) -> None:
    around, spelling = HOSTS[host]
    use = f"struct Holder {{ {spelling} item; }}; int f(Holder *h);"
    for side, rec in (("old", _OLD), ("new", EDITS[edit])):
        where = tmp_path / side
        where.mkdir()
        header = around.format(rec=rec)
        (where / "api.h").write_text(f"#pragma once\n{header}\n{use}\n")
        build(where, "int f(Holder *h) { return h->item.value; }")
    moved = _layout(tmp_path / "old", spelling) != _layout(tmp_path / "new", spelling)
    assert moved == (edit == "shifted")
    found = compare(tmp_path, frontend=frontend)
    assert bool(_LAYOUT_BREAKS & found.keys()) == moved, found


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("result", ["{}", "{} *", "const {} &"])
def test_a_nested_class_the_header_never_completes(
    tmp_path: Path, result: str, frontend: str
) -> None:
    """A signature alone does not instantiate ``Host<int>::Rec``: clang shows
    it as declared there. Its template defines it, so a client can use it and
    a new size breaks that client; only a class without a body is opaque."""
    spelling = result.format("Host<int>::Rec")
    kinds = {}
    for body in ("{ char s; @ int m; }", ""):
        root = tmp_path / ("defined" if body else "declared")
        for side, extra in (("old", ""), ("new", "long more;")):
            where = root / side
            where.mkdir(parents=True)
            (where / "api.h").write_text(
                f"template <class T> struct Host {{ struct Rec {body}; T v; }};\n"
                f"{spelling} make();\n".replace("@", extra)
            )
            build(where, "extern int anchor; int anchor = 1;")
        kinds[bool(body)] = _LAYOUT_BREAKS & compare(root, frontend=frontend).keys()
    assert kinds[True]
    assert not kinds[False]


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("g++"), reason="needs g++")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", EDITS)
@pytest.mark.parametrize("result", ["{}", "{} *", "const {} &"])
def test_a_class_only_signatures_name_is_judged_by_its_layout(
    tmp_path: Path, result: str, edit: str, frontend: str
) -> None:
    """As above with no member of the type: clang lists no member of the class
    then, and its template says which ones the layout is of."""
    around, spelling = HOSTS["member"]
    for side, rec in (("old", _OLD), ("new", EDITS[edit])):
        where = tmp_path / side
        where.mkdir()
        header = around.format(rec=rec)
        (where / "api.h").write_text(f"{header}\n{result.format(spelling)} make();\n")
        build(where, "extern int anchor; int anchor = 1;")
    moved = _layout(tmp_path / "old", spelling) != _layout(tmp_path / "new", spelling)
    found = compare(tmp_path, frontend=frontend)
    assert bool(_LAYOUT_BREAKS & found.keys()) == moved, found


def _record(name: str, *fields: tuple[str, str], size: int | None = None) -> RecordType:
    return RecordType(
        name=name.rsplit("::", 1)[-1],
        qualified_name=name,
        kind="struct",
        size_bits=size,
        fields=[TypeField(name=n, type=t) for n, t in fields],
        is_template_pattern=size is None,
    )


_AB = (("a", "long"), ("b", "char"))


@pytest.mark.parametrize(
    ("instance", "needed"),
    [
        (_record("Host<int>::Rec", *_AB, size=128), False),
        # A member that names the parameter: other instances differ.
        (_record("Host<int>::Rec", ("a", "int"), ("b", "char"), size=64), True),
        # Another class, and an instance of which nothing is known.
        (_record("Other<int>::Rec", *_AB, size=128), True),
    ],
)
def test_a_measured_instance_stands_for_a_pattern_it_repeats(
    instance: RecordType, needed: bool
) -> None:
    pattern = _record("Host::Rec", *_AB)
    side = [pattern, instance]
    assert pattern_needed(side, side, True)(pattern) is needed
    assert pattern_needed(side, side, True)(instance)
    # One release alone proves nothing about the edit.
    assert pattern_needed(side, [pattern], True)(pattern)
    assert not pattern_needed(side, side, False)(pattern)


def _laid_out(*types: str | None) -> dict[str, object]:
    """What the layout pass says of ``Host<int>::Rec``; an older tool has no types."""
    fields = [
        {"name": name, "offset_bits": 64 * n} | ({"type": kind} if kind else {})
        for n, (name, kind) in enumerate(zip("ab", types, strict=True))
    ]
    return {"size_bits": 128, "fields": fields}


@pytest.mark.parametrize(
    ("declared", "measured", "taken"),
    [
        ("long", "long", True),
        ("bool", "_Bool", True),
        ("Known *", "Known *", True),
        ("int Known::*", "int struct Known::*", True),
        # A member of class type is printed by its full name.
        ("Known", "struct Known", True),
        ("const Known", "struct Known", True),
        ("In", "struct Host::In", True),
        ("Alias", "struct Known", True),
        ("::Known", "struct Known", True),
        # The parameter, also where a global class has its name.
        ("T", "int", False),
        ("Known", "int", False),
        ("Known", "struct other::Known", False),
        ("Known *", "int *", False),
        # Another specialization, and a layout that names no type.
        ("long", "double", False),
        ("long", None, False),
        # A parameter may be called like two words of a type.
        ("unsignedint", "unsigned int", False),
        ("unsigned int", "unsigned int", True),
        ("Known*const", "Known * const", True),
    ],
)
def test_a_lazy_class_takes_members_of_the_types_it_has(
    declared: str, measured: str | None, taken: bool
) -> None:
    pattern = _record("Host::Rec", ("a", declared), ("b", "char"))
    assert _filled([pattern], _laid_out(measured, "char")) is taken


@pytest.mark.parametrize(
    ("change", "patterns", "taken"),
    [
        ({}, [_record("Host::Rec", *_AB)], True),
        # The layout is of other members than the template declares.
        ({}, [_record("Host::Rec", *_AB, ("c", "int"))], False),
        ({}, [_record("Host::Rec", *_AB[::-1])], False),
        ({}, [_record("Other::Rec", *_AB)], False),
        # Of a partial specialization and the primary, the one laid out.
        (
            {},
            [_record("Host::Rec", *_AB), _record("Host<X *>::Rec", ("a", "int"))],
            True,
        ),
        # Not lazy: the class is complete, or is no instance of a template.
        ({"is_opaque": False}, [_record("Host::Rec", *_AB)], False),
        ({"qualified_name": "Host::Rec"}, [_record("Host::Rec", *_AB)], False),
    ],
)
def test_a_lazy_class_takes_the_members_its_layout_confirms(
    change: dict[str, object], patterns: list[RecordType], taken: bool
) -> None:
    assert _filled(patterns, _laid_out("long", "char"), **change) is taken


def _bits(width: int | None, **facts: object) -> RecordType:
    a, b = TypeField(name="a", type="long"), TypeField(name="b", type="char")
    if width is not None:
        a = replace(a, is_bitfield=True, bitfield_bits=width)
    return replace(_record("Host::Rec"), fields=[replace(a, **facts), b])


@pytest.mark.parametrize(
    ("patterns", "taken"),
    [
        ([_bits(7)], True),
        ([_bits(1)], False),
        ([_bits(None)], False),
        # The width tells the primary from a partial specialization.
        ([_bits(7), _bits(1)], True),
        ([_bits(7), _bits(7)], True),
        # The layout fits both, and they differ in what it does not show.
        ([_bits(7), _bits(7, access=AccessLevel.PRIVATE)], False),
    ],
)
def test_a_lazy_class_takes_no_member_the_layout_leaves_open(
    patterns: list[RecordType], taken: bool
) -> None:
    facts = _laid_out("long", "char")
    facts["fields"][0]["bitfield_bits"] = 7  # type: ignore[index]
    assert _filled(patterns, facts) is taken


def _filled(
    patterns: list[RecordType], facts: dict[str, object], **change: object
) -> bool:
    lazy = replace(_record("Host<int>::Rec"), is_template_pattern=False, is_opaque=True)
    lazy = replace_with_fact_sync(lazy, **change)
    snapshot = AbiSnapshot(
        library="lib",
        version="1",
        types=[*patterns, _record("Known", ("x", "int"), size=32), lazy],
        typedefs={"Alias": "Again", "Again": "Known"},
    )
    filled = LazyMembers(snapshot)(lazy, facts)
    if filled is lazy:
        return False
    declared = patterns[0].fields
    assert [(f.name, f.type) for f in filled.fields] == [
        (f.name, f.type) for f in declared
    ]
    # The pattern's own fields are not shared: offsets are written into these.
    assert not {id(f) for f in filled.fields} & {id(f) for f in declared}
    return True


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures")
@pytest.mark.skipif(not shutil.which("clang++"), reason="needs clang++")
def test_no_member_gets_the_type_of_a_parameter_or_another_specialization(
    tmp_path: Path,
) -> None:
    header = tmp_path / "api.h"
    header.write_text(
        "struct T { int y; };\n"
        "template <class T> struct Host { struct Rec { T a; char b; }; };\n"
        "template <class X> struct Box { struct Rec { long a; char b; }; };\n"
        "template <class X> struct Box<X *> { struct Rec { double a; char b; }; };\n"
        "template <class X> struct Bit { struct Rec { unsigned a : 1; char b; }; };\n"
        "template <class X> struct Bit<X *> "
        "{ struct Rec { unsigned a : 7; char b; }; };\n"
        "Host<int>::Rec *one();\nBox<int *>::Rec *two();\nBox<int>::Rec *three();\n"
        "Bit<int *>::Rec *four();\nBit<int>::Rec *five();\n"
    )
    snapshot = build_header_only_snapshot(
        library_hint=None,
        version="1",
        headers=[header],
        extra_includes=[],
        dump_manifest=None,
        backend="clang",
        compile=None,
        lang="c++",
        lang_explicit=True,
        public_headers=[header],
        public_header_dirs=[],
    )
    types = {
        t.qualified_name: [f.type for f in t.fields]
        for t in snapshot.declarations.types
        if t.name == "Rec" and not t.is_template_pattern
    }
    assert types == {
        "Host<int>::Rec": [],
        "Box<int>::Rec": ["long", "char"],
        "Box<int *>::Rec": ["double", "char"],
        "Bit<int *>::Rec": ["unsigned int", "char"],
        "Bit<int>::Rec": ["unsigned int", "char"],
    }
    widths = {
        t.qualified_name: t.fields[0].bitfield_bits
        for t in snapshot.declarations.types
        if t.qualified_name in ("Bit<int *>::Rec", "Bit<int>::Rec")
    }
    assert widths == {"Bit<int *>::Rec": 7, "Bit<int>::Rec": 1}
