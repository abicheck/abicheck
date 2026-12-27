"""Built-in clang record-layout pass (known-gaps 2026-11-04, clang layout).

The parser is checked against the layout clang itself dumps, cross-checked
against ``sizeof``/``offsetof`` from a real compile when a compiler exists
(an oracle independent of the parser), and against fixed dumps otherwise.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.record_layout_dump import (
    normalized_record_name,
    parse_record_layout_dump,
    probe_source,
    probeable_record_name,
)
from abicheck.extract.headers.clang.records import alias_template_target
from abicheck.serialization import load_snapshot
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS
from abiforge.model.single_factors import HEADERS
from tests._abicheck_subprocess import abicheck_command, abicheck_env

_DERIVED_DUMP = """
*** Dumping AST Record Layout
         0 | class Base
         0 |   (Base vtable pointer)
         8 |   int base_id
        12 |   int extra_field
           | [sizeof=16, dsize=16, align=8,
           |  nvsize=16, nvalign=8]

*** Dumping AST Record Layout
         0 | class Derived
         0 |   class Base (primary base)
         0 |     (Base vtable pointer)
         8 |     int base_id
        12 |     int extra_field
        16 |   int value
           | [sizeof=24, dsize=20, align=8,
           |  nvsize=20, nvalign=8]
"""

_BITFIELD_DUMP = """
*** Dumping AST Record Layout
         0 | struct ns::Flags<int>
     0:0-2 |   unsigned int a
     0:3-7 |   unsigned int b
         1 |   char c
         8 |   struct ns::Inner inner
         8 |     long q
           | [sizeof=16, dsize=16, align=8,
           |  nvsize=16, nvalign=8]
"""


def test_parse_top_level_members_only_and_bases() -> None:
    recs = {r["qualified_name"]: r for r in parse_record_layout_dump(_DERIVED_DUMP)}
    assert set(recs) == {"Base", "Derived"}
    base, derived = recs["Base"], recs["Derived"]
    assert (base["size_bits"], base["alignment_bits"], base["vptr_offset_bits"]) == (
        128,
        64,
        0,
    )
    assert base["fields"] == [
        {"name": "base_id", "offset_bits": 64, "type": "int"},
        {"name": "extra_field", "offset_bits": 96, "type": "int"},
    ]
    # The base's own members (deeper indent) never leak into Derived.
    assert derived["fields"] == [{"name": "value", "offset_bits": 128, "type": "int"}]
    assert derived["bases"] == [{"name": "Base", "offset_bits": 0, "is_virtual": False}]
    assert derived["data_size_bits"] == 160
    assert "vptr_offset_bits" not in derived


def test_parse_bitfields_and_nested_by_value() -> None:
    (rec,) = parse_record_layout_dump(_BITFIELD_DUMP)
    assert rec["qualified_name"] == "ns::Flags<int>"
    assert rec["fields"] == [
        {"name": "a", "offset_bits": 0, "type": "unsigned int", "bitfield_bits": 3},
        {"name": "b", "offset_bits": 3, "type": "unsigned int", "bitfield_bits": 5},
        {"name": "c", "offset_bits": 8, "type": "char"},
        {"name": "inner", "offset_bits": 64, "type": "struct ns::Inner"},
    ]


def test_template_probe_requires_layout_of_an_unambiguous_member() -> None:
    raw = "ns::Storage<Mode::one>"
    canonical = "ns::Storage<ns::Mode(1)>"
    record = f"""
*** Dumping AST Record Layout
         0 | struct {raw}
         0 |   unsigned int n
           | [sizeof=4, dsize=4, align=4,
           |  nvsize=4, nvalign=4]
"""
    wrapper = f"""
*** Dumping AST Record Layout
         0 | struct __abicheck_layout_probe::__abicheck_record_0
         0 |   struct {raw} __abicheck_target
         0 |     unsigned int n
           | [sizeof=4, dsize=4, align=4,
           |  nvsize=4, nvalign=4]
"""
    (facts,) = parse_record_layout_dump(record + wrapper, [canonical])
    assert facts["qualified_name"] == raw
    assert facts["probe_aliases"] == [canonical]
    assert parse_record_layout_dump(wrapper, [canonical]) == []
    conflict = record.replace("sizeof=4", "sizeof=8")
    (ambiguous,) = parse_record_layout_dump(record + conflict + wrapper, [canonical])
    assert "probe_aliases" not in ambiguous


@pytest.mark.integration
def test_enum_probe_links_layout_to_exact_specialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "clang")
    monkeypatch.delenv("ABICHECK_CLANG_LAYOUT_TOOL", raising=False)
    edit = next(e for e in HEADERS if e.name == "explicit-enum-layout-growth")
    target = "S<ns::Tag, ns::Tag(0)>"
    sibling = "S<ns::Other, ns::Other(0)>"
    snaps = []
    for side, contents, layout in (
        ("old", edit.before, (8, 8)),
        ("new", edit.after, (32, 32)),
    ):
        header = tmp_path / f"{side}.hpp"
        header.write_text(contents)
        for witness, should_compile in (
            (edit.client, side == "old"),
            (PROJECT_CONTROLS[edit.name], True),
        ):
            result = subprocess.run(
                [clang, "-std=c++17", "-x", "c++", "-fsyntax-only", "-"],
                input=f'#include "{header}"\n{witness}',
                text=True,
                capture_output=True,
                check=False,
            )
            assert (result.returncode == 0) == should_compile, result.stderr
        snap = tmp_path / f"{side}.json"
        subprocess.run(
            abicheck_command("dump", "--depth", "headers", "-H", header, "-o", snap),
            check=True,
            env=abicheck_env(),
        )
        snaps.append(snap)
        records = {t.name: t for t in load_snapshot(snap).declarations.types}
        assert (records[target].size_bits, records[target].alignment_bits) == layout
        assert (records[sibling].size_bits, records[sibling].alignment_bits) == (8, 8)
        assert records["Native<signed char>"].size_bits == 8
    report = tmp_path / "compare.json"
    result = subprocess.run(
        abicheck_command(
            "compare", *snaps, "--contract", "all", "-o", f"json={report}"
        ),
        check=False,
        env=abicheck_env(),
    )
    assert result.returncode == 4
    changes = json.loads(report.read_text())["changes"]
    assert {c["symbol"] for c in changes} == {target}
    assert {
        "type_size_changed",
        "type_alignment_changed",
        "type_field_added_compatible",
    } == {c["kind"] for c in changes}


#: Shapes the parser dropped before generation 39, as clang 18 prints them.
_SHAPES_DUMP = """
*** Dumping AST Record Layout
         0 | struct Tag (empty)
           | [sizeof=1, dsize=1, align=1,
           |  nvsize=1, nvalign=1]

*** Dumping AST Record Layout
         0 | struct W
         0 |   struct Tag (base) (empty)
         0 |   struct Payload (base)
         0 |     int x
         4 |   int y
         8 |   struct Tag t (empty)
           | [sizeof=12, dsize=12, align=4,
           |  nvsize=12, nvalign=4]

*** Dumping AST Record Layout
         0 | struct V
         8 |   int z
         0 |   struct L (primary virtual base)
         0 |     (L vtable pointer)
        16 |   struct M (virtual base)
        16 |     int m
           | [sizeof=24, dsize=20, align=8,
           |  nvsize=12, nvalign=8]

*** Dumping AST Record Layout
         0 | struct A
         0 |   int tag
         4 |   union A::(anonymous at ./t.hpp:6:21)\x20
         4 |     int i
         4 |     struct A::(anonymous union)::(anonymous at ./t.hpp:6:40)\x20
         4 |       short lo
         6 |       short hi
         8 |   struct A::(unnamed at ./t.hpp:6:48) s
         8 |     char c
        12 |   int after
        16 |   struct A::(anonymous at ./t.hpp:6:70)\x20
        16 |   int last
           | [sizeof=20, dsize=20, align=4,
           |  nvsize=16, nvalign=4]

*** Dumping AST Record Layout
         0 | T
         0 |   int a
           | [sizeof=4, align=4]
"""


def test_parse_shapes_empty_virtual_anonymous_and_c_typedef() -> None:
    recs = {r["qualified_name"]: r for r in parse_record_layout_dump(_SHAPES_DUMP)}
    assert set(recs) == {"Tag", "W", "V", "A", "T"}
    # An empty record is sized, under its own name (no "(empty)" tag).
    assert recs["Tag"]["size_bits"] == 8
    # An empty base keeps its offset; an empty by-value member keeps its name.
    assert recs["W"]["bases"] == [
        {"name": "Tag", "offset_bits": 0, "is_virtual": False},
        {"name": "Payload", "offset_bits": 0, "is_virtual": False},
    ]
    assert recs["W"]["fields"] == [
        {"name": "y", "offset_bits": 32, "type": "int"},
        {"name": "t", "offset_bits": 64, "type": "struct Tag"},
    ]
    # Both virtual-base spellings are bases, marked virtual -- never fields.
    assert recs["V"]["bases"] == [
        {"name": "L", "offset_bits": 0, "is_virtual": True},
        {"name": "M", "offset_bits": 128, "is_virtual": True},
    ]
    assert recs["V"]["fields"] == [{"name": "z", "offset_bits": 64, "type": "int"}]
    # Unnamed member aggregates flatten (nested ones too); a named member of
    # unnamed type is one field, and the members after them stay top level.
    assert recs["A"]["fields"] == [
        {"name": "tag", "offset_bits": 0, "type": "int"},
        {"name": "i", "offset_bits": 32, "type": "int"},
        {"name": "lo", "offset_bits": 32, "type": "short"},
        {"name": "hi", "offset_bits": 48, "type": "short"},
        {"name": "s", "offset_bits": 64, "type": "struct A::(unnamed at ./t.hpp:6:48)"},
        {"name": "after", "offset_bits": 96, "type": "int"},
        # An empty unnamed member has no members; the next line is the
        # record's own member again, not one of its (absent) children.
        {"name": "last", "offset_bits": 128, "type": "int"},
    ]
    # C prints a typedef naming an unnamed struct with no tag keyword.
    assert recs["T"]["size_bits"] == 32 and "data_size_bits" not in recs["T"]


def test_virtual_base_offset_is_not_applied() -> None:
    """``base_offsets`` holds direct non-virtual bases (castxml and DWARF record
    no virtual-base offset): a virtual base the layout reports is dropped."""
    from abicheck.extract.headers.clang.layout_tool import apply_layout_facts
    from abicheck.model import AbiSnapshot, RecordType

    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[RecordType(name="V", kind="struct", qualified_name="V")],
    )
    facts = {
        "qualified_name": "V",
        "size_bits": 192,
        "fields": [],
        "bases": [
            {"name": "ns::N", "offset_bits": 64, "is_virtual": False},
            {"name": "L", "offset_bits": 0, "is_virtual": True},
        ],
    }
    (rec,) = apply_layout_facts(snap, [facts]).declarations.types
    assert rec.base_offsets == {"N": 64}


@pytest.mark.parametrize(
    "text",
    ["", "garbage", "*** Dumping AST Record Layout\n  0 | class X\n", "***"],
)
def test_parse_rejects_incomplete_entries(text: str) -> None:
    assert parse_record_layout_dump(text) == []


@pytest.mark.parametrize(
    ("name", "ok"),
    [
        ("Foo", True),
        ("ns::Foo<int>", True),
        ("", False),
        ("::Foo", False),
        ("(anonymous struct at a.h:1:1)", False),
        ("ns::(unnamed union at a.h:3:1)", False),
        ("(lambda at a.h:2:3)", False),
    ],
)
def test_probeable_record_name(name: str, ok: bool) -> None:
    assert probeable_record_name(name) is ok


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("ns::A<int, long>", "ns::A<int,long>"),
        ("struct ns::A", "ns::A"),
        ("class Buffer<int>", "Buffer< int >"),
    ],
)
def test_normalized_record_name_equates_spellings(a: str, b: str) -> None:
    assert normalized_record_name(a) == normalized_record_name(b)


@pytest.mark.parametrize(
    ("written", "desugared", "expected"),
    [
        # alias template -> its (different) target template
        (
            "detail::pimpl<detail::impl>",
            "std::shared_ptr<mylib::detail::impl>",
            "std::shared_ptr<mylib::detail::impl>",
        ),
        (
            "const pimpl<X> *",
            "const std::unique_ptr<X> *",
            "const std::unique_ptr<X> *",
        ),
        # plain typedef / ordinary specialization keep the written spelling
        ("std::size_t", "unsigned long", "std::size_t"),
        (
            "std::vector<int>",
            "std::vector<int, std::allocator<int>>",
            "std::vector<int>",
        ),
        ("Foo<int>::type", "int", "Foo<int>::type"),
        ("pimpl<X>", "", "pimpl<X>"),
        # same last segment, different template: a::Box aliases b::Box
        ("a::Box<int>", "b::Box<int>", "b::Box<int>"),
        # same template written without its leading scope
        ("vector<int>", "std::vector<int, std::allocator<int>>", "vector<int>"),
    ],
)
def test_alias_template_target(written: str, desugared: str, expected: str) -> None:
    assert alias_template_target(written, desugared) == expected


def _leak_snap(records: list[tuple[str, str]], *, base: str = "detail::Impl", fns=()):
    """Records ``(name, qualified_name)`` as clang writes them; every ``P``
    derives from *base*, spelled as written inside its namespace."""
    from abicheck.model import AbiSnapshot, RecordType

    types = [
        RecordType(
            name=n,
            kind="struct",
            qualified_name=q,
            bases=[base] if n == "P" else [],
        )
        for n, q in records
    ]
    return AbiSnapshot(library="l", version="1", types=types, functions=list(fns))


@pytest.mark.parametrize(
    ("records", "resolved", "aliased"),
    [
        # found from P's enclosing namespace lib -> lib::detail::Impl
        ([("P", "lib::P"), ("Impl", "lib::detail::Impl")], True, True),
        # found in P's own scope (nested class lookup comes first)
        ([("P", "lib::P"), ("Impl", "lib::P::detail::Impl")], True, True),
        # name lookup finds nothing: other::detail::Impl is not visible from lib::P
        ([("P", "lib::P"), ("Impl", "other::detail::Impl")], False, False),
        # two records share the bare name Impl: the lookup still finds the
        # right one, but the ambiguous bare name is never an alias
        (
            [("P", "lib::P"), ("Impl", "lib::detail::Impl"), ("Impl", "x::Impl")],
            True,
            False,
        ),
        # two records named P: each is walked under its own qualified scope,
        # so lib::P resolves the base (y::P cannot see lib::detail)
        (
            [("P", "lib::P"), ("P", "y::P"), ("Impl", "lib::detail::Impl")],
            True,
            True,
        ),
    ],
)
def test_leak_paths_resolve_scope_spelled_base_by_name_lookup(
    records: list[tuple[str, str]], resolved: bool, aliased: bool
) -> None:
    from abicheck.compare.internal_leak_paths import compute_leak_paths

    target = next(q for n, q in records if n == "Impl" and "detail" in q)
    paths = compute_leak_paths(_leak_snap(records))
    assert (target in paths) is resolved
    assert ("Impl" in paths) is aliased
    if resolved:
        # every path to the resolved record starts at the P that can see it
        assert {p[0] for p in paths[target]} == {"type:lib::P"}


def test_leak_paths_resolve_a_signature_from_the_mangled_scope() -> None:
    # A public function returning detail::Impl by value, its name written bare
    # (as both header frontends write it): the lookup scope comes from the
    # mangling (lib::make), so the spelling resolves to lib::detail::Impl.
    # A field written from other::Q, where detail::Impl names nothing, must
    # not be attributed to it.
    from abicheck.compare.internal_leak_paths import compute_leak_paths
    from abicheck.model import AbiSnapshot, Function, RecordType, TypeField, Visibility

    make = Function(
        name="make",
        mangled="_ZN3lib4makeEv",
        return_type="detail::Impl",
        visibility=Visibility.PUBLIC,
    )
    snap = AbiSnapshot(
        library="l",
        version="1",
        functions=[make],
        types=[
            RecordType(
                name="Q",
                kind="struct",
                qualified_name="other::Q",
                fields=[TypeField(name="x", type="detail::Impl")],
            ),
            RecordType(name="Impl", kind="struct", qualified_name="lib::detail::Impl"),
        ],
    )
    paths = compute_leak_paths(snap)
    assert paths["lib::detail::Impl"] == [["fn:make", "lib::detail::Impl"]]
    assert paths["Impl"] == paths["lib::detail::Impl"]


def test_leak_paths_use_each_sides_own_scopes() -> None:
    # P moved from lib to lib2 between releases: each side resolves the base
    # against its own declarations only.
    from abicheck.compare.internal_leak_paths import compute_leak_paths

    old = compute_leak_paths(
        _leak_snap([("P", "lib::P"), ("Impl", "lib::detail::Impl")])
    )
    new = compute_leak_paths(
        _leak_snap([("P", "lib2::P"), ("Impl", "lib::detail::Impl")])
    )
    assert "lib::detail::Impl" in old
    # From lib2::P, detail::Impl is not visible.
    assert "lib::detail::Impl" not in new


def test_exact_layout_key_is_never_shadowed_by_a_normalized_one() -> None:
    from abicheck.extract.headers.clang.layout_tool import apply_layout_facts
    from abicheck.model import AbiSnapshot, RecordType

    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[
            RecordType(name='Box<"ab">', kind="struct", qualified_name='Box<"ab">'),
            RecordType(name="A<int,long>", kind="struct", qualified_name="A<int,long>"),
        ],
    )
    records = [
        {"qualified_name": 'Box<"a b">', "size_bits": 8, "fields": []},
        {"qualified_name": 'Box<"ab">', "size_bits": 16, "fields": []},
        {"qualified_name": "A<int, long>", "size_bits": 32, "fields": []},
    ]
    sizes = {
        t.name: t.size_bits
        for t in apply_layout_facts(snap, records).declarations.types
    }
    # exact key wins; a unique normalized key still matches
    assert sizes == {'Box<"ab">': 16, "A<int,long>": 32}
    # two dumped records sharing a normalized key: no guess
    ambiguous = [
        {"qualified_name": "A<int, long>", "size_bits": 32, "fields": []},
        {"qualified_name": "A< int,long >", "size_bits": 64, "fields": []},
    ]
    sizes = {
        t.name: t.size_bits
        for t in apply_layout_facts(snap, ambiguous).declarations.types
    }
    assert sizes["A<int,long>"] is None


def test_unscoped_layout_key_is_a_unique_last_resort() -> None:
    """Newer clang prints an explicit instantiation's template arguments as
    written; the canonical AST spelling still finds its layout when the
    scope-free key is unique on both sides, and never when it is not."""
    from abicheck.extract.headers.clang.layout_tool import apply_layout_facts
    from abicheck.model import AbiSnapshot, RecordType

    def snap(*names: str) -> AbiSnapshot:
        return AbiSnapshot(
            library="l",
            version="1",
            types=[RecordType(name=n, kind="class", qualified_name=n) for n in names],
        )

    canonical = "lib::detail::B<lib::task::tag>"
    as_written = [
        {"qualified_name": "lib::detail::B<task::tag>", "size_bits": 64, "fields": []}
    ]
    sized = apply_layout_facts(snap(canonical), as_written)
    assert sized.declarations.types[0].size_bits == 64
    # two snapshot records collapse to one scope-free key: no guess
    both = apply_layout_facts(snap(canonical, "lib::detail::B<other::tag>"), as_written)
    assert [t.size_bits for t in both.declarations.types] == [None, None]
    # two dumped records collapse to one scope-free key: no guess
    two = [*as_written, {**as_written[0], "qualified_name": "x::B<y::tag>"}]
    assert (
        apply_layout_facts(snap(canonical), two).declarations.types[0].size_bits is None
    )


_ORACLE_HEADER = """
#include <cstddef>
namespace ns {
struct Base { virtual ~Base(); int id; char tag; };
struct Derived : Base { short s; double d; };
template <class T> struct Box { T a; char b; T c; };
extern template struct Box<long>;
}
"""

_ORACLE_RECORDS = {
    "ns::Base": ("id", "tag"),
    "ns::Derived": ("s", "d"),
    "ns::Box<long>": ("a", "b", "c"),
}


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("clang++") is None,
    reason="needs a clang++ toolchain with a compatible C++ standard library",
)
def test_probe_layout_matches_compiled_sizeof_offsetof(tmp_path: Path) -> None:
    """Every size/offset the parser reports equals what a compiled program
    measures with sizeof/offsetof (an oracle outside the parser)."""
    header = tmp_path / "h.hpp"
    header.write_text(_ORACLE_HEADER, encoding="utf-8")
    probe = tmp_path / "probe.cpp"
    probe.write_text(
        probe_source(f'#include "{header}"\n', list(_ORACLE_RECORDS)), encoding="utf-8"
    )
    dump = subprocess.run(
        [
            "clang++",
            "-std=c++17",
            "-fsyntax-only",
            "-Xclang",
            "-fdump-record-layouts",
            str(probe),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    recs = {r["qualified_name"]: r for r in parse_record_layout_dump(dump)}

    lines = [
        "#include <cstdio>",
        "#include <cstddef>",
        f'#include "{header}"',
        '#pragma clang diagnostic ignored "-Winvalid-offsetof"',
        "ns::Base::~Base() {}",
        "template struct ns::Box<long>;",
        "int main() {",
    ]
    for rec, fields in _ORACLE_RECORDS.items():
        lines.append(f'std::printf("{rec} size %zu\\n", sizeof({rec}));')
        for f in fields:
            lines.append(f'std::printf("{rec} {f} %zu\\n", offsetof({rec}, {f}));')
    lines.append("}")
    src = tmp_path / "oracle.cpp"
    src.write_text("\n".join(lines), encoding="utf-8")
    exe = tmp_path / "oracle"
    subprocess.run(["clang++", "-std=c++17", str(src), "-o", str(exe)], check=True)
    measured = subprocess.run(
        [str(exe)], capture_output=True, text=True, check=True
    ).stdout

    for line in measured.splitlines():
        rec, what, value = line.rsplit(" ", 2)
        facts = recs[rec]
        if what == "size":
            assert facts["size_bits"] == int(value) * 8, line
        else:
            offsets = {f["name"]: f["offset_bits"] for f in facts["fields"]}
            assert offsets[what] == int(value) * 8, line


_SHAPES_CXX = """
struct Tag {};
struct Payload { int x; };
struct W : Tag, Payload { int y; Tag t; };
struct L { virtual ~L(); long q; };
struct M { int m; };
struct V : virtual L, virtual M { int z; };
struct N { char n; };
struct D : N, Payload { short s; };
struct A { int tag; union { int i; struct { short lo; short hi; }; }; struct { char c; } s; int after; };
"""
#: record -> (fields offsetof can name, non-virtual bases, virtual bases)
_SHAPES_CXX_RECORDS = {
    "Tag": ((), (), ()),
    "W": (("y", "t"), ("Tag", "Payload"), ()),
    "V": (("z",), (), ("L", "M")),
    "D": (("s",), ("N", "Payload"), ()),
    "A": (("tag", "i", "lo", "hi", "s", "after"), (), ()),
}
_SHAPES_C = """
struct P { int x; char c; };
typedef struct { int a; union { int i; float f; }; char tail; } T;
union U { int i; double d; };
"""
_SHAPES_C_RECORDS = {"P": ("x", "c"), "T": ("a", "i", "f", "tail"), "U": ("i", "d")}


def _clang_layouts(tmp_path: Path, lang: str, header: str, names: list[str]) -> dict:
    ext = "hpp" if lang == "c++" else "h"
    hdr = tmp_path / f"shapes.{ext}"
    hdr.write_text(header, encoding="utf-8")
    probe = tmp_path / ("probe.cpp" if lang == "c++" else "probe.c")
    probe.write_text(
        probe_source(f'#include "{hdr}"\n', names, c_mode=lang == "c"),
        encoding="utf-8",
    )
    dump = subprocess.run(
        [
            "clang",
            "-x",
            lang,
            "-fsyntax-only",
            "-ferror-limit=0",
            "-Xclang",
            "-fdump-record-layouts",
            str(probe),
        ],
        capture_output=True,
        text=True,
    ).stdout
    return {r["qualified_name"]: r for r in parse_record_layout_dump(dump)}, hdr


def _measure(tmp_path: Path, lang: str, src_lines: list[str]) -> list[str]:
    src = tmp_path / ("m.cpp" if lang == "c++" else "m.c")
    src.write_text("\n".join(src_lines), encoding="utf-8")
    exe = tmp_path / "m"
    subprocess.run(
        [
            "clang",
            "-x",
            lang,
            str(src),
            "-o",
            str(exe),
            *(["-lstdc++"] if lang == "c++" else []),
        ],
        check=True,
    )
    return subprocess.run(
        [str(exe)], capture_output=True, text=True, check=True
    ).stdout.splitlines()


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("clang") is None,
    reason="needs clang and a compatible C++ standard library",
)
def test_new_shapes_match_compiled_sizeof_offsetof_and_base_casts(
    tmp_path: Path,
) -> None:
    """Empty records, empty and virtual bases and flattened anonymous members:
    each size, field offset and base offset the parser reports equals what a
    compiled program measures (sizeof, offsetof, a derived-to-base pointer
    cast) -- an oracle outside the parser."""
    recs, hdr = _clang_layouts(tmp_path, "c++", _SHAPES_CXX, list(_SHAPES_CXX_RECORDS))
    lines = [
        "#include <cstdio>",
        "#include <cstddef>",
        f'#include "{hdr}"',
        '#pragma clang diagnostic ignored "-Winvalid-offsetof"',
        "L::~L() {}",
        "int main() {",
    ]
    for rec, (fields, bases, vbases) in _SHAPES_CXX_RECORDS.items():
        lines.append(f'std::printf("{rec} size %zu\\n", sizeof({rec}));')
        lines += [
            f'std::printf("{rec} f:{f} %zu\\n", offsetof({rec}, {f}));' for f in fields
        ]
        if bases or vbases:
            lines.append(f"{{ static {rec} o;")
            lines += [
                f'std::printf("{rec} b:{b} %td\\n", (char*)static_cast<{b}*>(&o) - (char*)&o);'
                for b in (*bases, *vbases)
            ]
            lines.append("}")
    lines.append("}")
    for line in _measure(tmp_path, "c++", lines):
        rec, what, value = line.rsplit(" ", 2)
        facts = recs[rec]
        if what == "size":
            assert facts["size_bits"] == int(value) * 8, line
        elif what.startswith("f:"):
            offsets = {f["name"]: f["offset_bits"] for f in facts["fields"]}
            assert offsets[what[2:]] == int(value) * 8, line
        else:
            base = next(b for b in facts["bases"] if b["name"] == what[2:])
            assert base["offset_bits"] == int(value) * 8, line
            assert base["is_virtual"] is (what[2:] in _SHAPES_CXX_RECORDS[rec][2]), line


@pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")
def test_c_probe_lays_out_tags_typedefs_and_unions(tmp_path: Path) -> None:
    """A C header: the probe names each record as struct, union and typedef,
    and every record is laid out exactly as a compiled C program measures."""
    recs, hdr = _clang_layouts(tmp_path, "c", _SHAPES_C, list(_SHAPES_C_RECORDS))
    spelled = {"P": "struct P", "T": "T", "U": "union U"}
    lines = [
        "#include <stdio.h>",
        "#include <stddef.h>",
        f'#include "{hdr}"',
        "int main(void) {",
    ]
    for rec, fields in _SHAPES_C_RECORDS.items():
        lines.append(f'printf("{rec} size %zu\\n", sizeof({spelled[rec]}));')
        lines += [
            f'printf("{rec} {f} %zu\\n", offsetof({spelled[rec]}, {f}));'
            for f in fields
        ]
    lines += ["return 0;", "}"]
    measured = _measure(tmp_path, "c", lines)
    assert len(measured) == sum(1 + len(f) for f in _SHAPES_C_RECORDS.values())
    for line in measured:
        rec, what, value = line.rsplit(" ", 2)
        facts = recs[rec]
        if what == "size":
            assert facts["size_bits"] == int(value) * 8, line
        else:
            offsets = {f["name"]: f["offset_bits"] for f in facts["fields"]}
            assert offsets[what] == int(value) * 8, line


#: Catalog cases whose expected kinds the clang backend used to miss
#: (known-gaps 2026-11-04): each must now report all of them.
_CATALOG_CASES = {
    "case17_template_abi": {"type_size_changed", "type_field_added"},
    "case43_base_class_member_added": {
        "type_size_changed",
        "type_field_offset_changed",
    },
    "case74_detail_base_class_changed": {"internal_type_leaks_via_public_api"},
    "case75_detail_embedded_by_value": {"internal_type_leaks_via_public_api"},
    "case76_detail_pimpl_vtable_changed": {"internal_type_leaks_via_public_api"},
    "case77_detail_templated_base_changed": {
        "type_field_added",
        "type_field_offset_changed",
        "type_size_changed",
    },
    "case80_pimpl_shared_to_unique": {"type_size_changed", "type_field_type_changed"},
}


@pytest.mark.integration
@pytest.mark.parametrize("case", sorted(_CATALOG_CASES))
def test_clang_backend_reports_catalog_kinds(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    if shutil.which("clang++") is None or shutil.which("g++") is None:
        pytest.skip("needs clang++ and g++")
    root = Path(__file__).resolve().parents[1] / "catalog" / "cases" / case
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "clang")
    monkeypatch.delenv("ABICHECK_CLANG_LAYOUT_TOOL", raising=False)
    snaps = []
    for v in ("v1", "v2"):
        header = next(p for p in sorted(root.glob(f"{v}.h*")))
        lib = tmp_path / f"lib{v}.so"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-g",
                "-shared",
                "-fPIC",
                f"-I{root}",
                str(root / f"{v}.cpp"),
                "-o",
                str(lib),
            ],
            check=True,
        )
        snap = tmp_path / f"{v}.json"
        subprocess.run(
            abicheck_command("dump", lib, "-H", header, "-o", snap),
            check=True,
            capture_output=True,
            env=abicheck_env(),
        )
        snaps.append(snap)
    report = tmp_path / "r.json"
    subprocess.run(
        abicheck_command("compare", *snaps, "-o", f"json={report}"),
        capture_output=True,
        env=abicheck_env(),
    )
    data = json.loads(report.read_text(encoding="utf-8"))
    kinds = {c["kind"] for c in data["changes"]}
    if case == "case77_detail_templated_base_changed":
        # `extern template class detail::descriptor_base<...>;` is written in
        # namespace mylib but names mylib::detail's template: the record takes
        # its semantic scope and is sized.
        base = {
            t.qualified_name: t.size_bits
            for t in load_snapshot(snaps[1]).declarations.types
        }
        key = "mylib::detail::descriptor_base<mylib::task::classification>"
        assert base[key] == 64, sorted(base.items(), key=str)  # two ints
    assert data["verdict"] == "BREAKING"
    assert _CATALOG_CASES[case] <= kinds, sorted(kinds)


@pytest.mark.parametrize(
    "target",
    ["--target=x86_64-w64-windows-gnu", "--target=x86_64-pc-windows-msvc", None],
)
def test_layout_pass_uses_the_binarys_abi_target(
    target: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The layout probe lays records out for the ABI the main header dump
    chose from the binary's exports (MinGW Itanium vs MSVC), never clang's
    host default: a different ABI moves the vptr and the base subobjects."""
    from abicheck.extract.headers.clang import layout_tool
    from abicheck.model import AbiSnapshot, RecordType

    header = tmp_path / "a.hpp"
    header.write_text("struct S { int a; };\n", encoding="utf-8")
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[RecordType(name="S", kind="struct", qualified_name="S")],
    )
    object.__setattr__(snap, "ast_producer", "clang")
    seen: dict[str, tuple[str, ...]] = {}

    def fake_run(binary, headers, includes, **kw):
        seen["tokens"] = tuple(kw["gcc_option_tokens"])
        return [{"qualified_name": "S", "size_bits": 32, "fields": []}]

    monkeypatch.delenv(layout_tool.LAYOUT_TOOL_ENV_VAR, raising=False)
    monkeypatch.setattr(layout_tool, "find_layout_tool_bin", lambda: None)
    monkeypatch.setattr(layout_tool, "_binary_abi_target", lambda *a: target)
    monkeypatch.setattr(layout_tool, "run_layout_tool", fake_run)
    out = layout_tool.attach_clang_layout(snap, [header], [], lang="c++", compile=None)
    assert (
        (target in seen["tokens"])
        if target
        else not any(t.startswith("--target") for t in seen["tokens"])
    )
    assert out.declarations.types[0].size_bits == 32


def test_binary_abi_target_is_none_for_a_linux_elf_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With an ELF/Itanium clang default the layout pass adds no --target (the
    default already matches), and resolving it never raises. clang's default
    triple is pinned so the result does not depend on the host: a Windows
    clang defaults to MSVC and correctly selects a GNU target instead (that
    matrix is covered exhaustively in tests/test_clang_binary_abi_target.py).
    """
    import abicheck.extract.headers.clang.abi_target as abi_target
    from abicheck.extract.headers.clang.layout_tool import _binary_abi_target
    from abicheck.model import AbiSnapshot, Function

    monkeypatch.setattr(
        abi_target, "_default_triple", lambda _sel, _dig: "x86_64-pc-linux-gnu"
    )
    snap = AbiSnapshot(
        library="l",
        version="1",
        functions=[Function(name="f", mangled="_Z1fv", return_type="void")],
    )
    assert _binary_abi_target(snap, "c++", None, ()) is None
