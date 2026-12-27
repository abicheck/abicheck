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
from abicheck.model import AbiSnapshot, RecordType, TypeField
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


_LAID_OUT = {
    "size_bits": 128,
    "fields": [{"name": "a", "offset_bits": 0}, {"name": "b", "offset_bits": 64}],
}


@pytest.mark.parametrize(
    ("change", "pattern", "taken"),
    [
        ({}, _record("Host::Rec", *_AB), True),
        # A type the snapshot knows, and one it does not: the parameter.
        ({}, _record("Host::Rec", ("a", "Known *"), ("b", "char")), True),
        ({}, _record("Host::Rec", ("a", "T"), ("b", "char")), False),
        # The layout is of other members than the template declares.
        ({}, _record("Host::Rec", *_AB, ("c", "int")), False),
        ({}, _record("Host::Rec", ("b", "char"), ("a", "long")), False),
        ({}, _record("Other::Rec", *_AB), False),
        # Not lazy: the class is complete, or is no instance of a template.
        ({"is_opaque": False}, _record("Host::Rec", *_AB), False),
        ({"qualified_name": "Host::Rec"}, _record("Host::Rec", *_AB), False),
    ],
)
def test_a_lazy_class_takes_the_members_its_layout_confirms(
    change: dict[str, object], pattern: RecordType, taken: bool
) -> None:
    lazy = replace(_record("Host<int>::Rec"), is_template_pattern=False, is_opaque=True)
    lazy = replace_with_fact_sync(lazy, **change)
    known = _record("Known", ("x", "int"), size=32)
    snapshot = AbiSnapshot(library="lib", version="1", types=[pattern, known, lazy])
    filled = LazyMembers(snapshot)(lazy, _LAID_OUT)
    assert (filled is not lazy) is taken
    assert [(f.name, f.type) for f in filled.fields] == (
        [(f.name, f.type) for f in pattern.fields] if taken else []
    )
    # The pattern's own fields are not shared: offsets are written into these.
    assert not {id(f) for f in filled.fields} & {id(f) for f in pattern.fields}
