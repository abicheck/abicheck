# SPDX-License-Identifier: Apache-2.0
"""A member under a new name is a rename only when its type is proved the same.

Bug class ``evidence.spelling_used_as_a_semantic_model``: a removed and
an added member with one type spelling were read as a rename, though CastXML
spells ``a::T`` and ``b::T`` alike, a typedef may have a new target, and an
unnamed struct has no spelling and no recorded offsets.

Oracle: a client built against the old header stores 5 in the member and the
library, old and new, hands it back. Each pair of member types meets each way
a member can change its name: another alternative of a union, another member of
a struct, and a move into or out of a nested struct.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.compare.member_types import MemberTypes, offsets_are_forced
from abicheck.compare.type_layout_diff import _removed_field_changes
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot, EnumType, RecordType, TypeField
from abicheck.model.dwarf_facts import FieldInfo, StructLayout
from abicheck.model.fact import Fact
from tests._integration_platform import LINUX_ONLY

_TWO = "namespace a { struct T { int x; }; } namespace b { struct T { float x; }; }"
_TEXT = (
    "template <class C, class A> struct basic { C c; A a; }; namespace lib {"
    " typedef basic<int, float> text;"
    " namespace wide { typedef basic<float, int> text; } }"
)

#: ``name: (old declarations, old member, new declarations, new member,
#: how the client stores 5, how the library reads the member)``
_TYPES = {
    "class": (_TWO, "a::T {}", _TWO, "b::T {}", "{}.x = 5", "{}.x"),
    "pointer": (
        _TWO,
        "const a::T *{}",
        _TWO,
        "const b::T *{}",
        "static a::T t = {{5}}; {} = &t",
        "{}->x",
    ),
    "typedef": ("typedef int X;", "X {}", "typedef float X;", "X {}", "{} = 5", "{}"),
    "unnamed_retyped": (
        "",
        "struct {{ int m; int n; }} {}",
        "",
        "struct {{ float m; int n; }} {}",
        "{}.m = 5",
        "{}.m",
    ),
    "unnamed_aligned": (
        "",
        "struct {{ char n; char m; }} {}",
        "",
        "struct {{ char n; char m __attribute__((aligned(2))); }} {}",
        "{}.m = 5",
        "{}.m",
    ),
    # ``text`` alone names two classes: only the resolved one tells them apart.
    "same_alias": (_TEXT, "lib::text {}", _TEXT, "lib::text {}", "{}.c = 5", "{}.c"),
    "alias": (_TEXT, "lib::text {}", _TEXT, "lib::wide::text {}", "{}.c = 5", "{}.c"),
    "same_scalar": ("", "int {}", "", "int {}", "{} = 5", "{}"),
    "same_class": (_TWO, "a::T {}", _TWO, "a::T {}", "{}.x = 5", "{}.x"),
    "same_unnamed": (
        "",
        "struct {{ int m; int n; }} {}",
        "",
        "struct {{ int m; int n; }} {}",
        "{}.m = 5",
        "{}.m",
    ),
}
_FLAT = "struct S {{ int k; {}; int e; }};"
_NESTED = "struct In {{ {}; }}; struct S {{ int k; In in; int e; }};"
#: ``name: (old record, old path, new record, new path)``
_PLACES = {
    "union": ("union S {{ {}; long z; }};", "p", "union S {{ {}; long z; }};", "q"),
    "struct": (_FLAT, "p", _FLAT, "q"),
    "into": (_FLAT, "p", _NESTED, "in.p"),
    "out_of": (_NESTED, "in.p", _FLAT, "p"),
}
#: ``{(backend, an unnamed struct): the places a safe rename is proved in}``
_PROVED = {
    ("castxml", False): set(_PLACES),
    ("castxml", True): {"union", "struct"},
    ("clang", False): {"union"},
    ("clang", True): set(),
}


def _build(root: Path, header: str, body: str) -> tuple[Path, Path]:
    root.mkdir()
    (root / "api.h").write_text(f"#pragma once\n{header}\nint get(const S *s);\n")
    (root / "api.cpp").write_text(f'#include "api.h"\nint get(const S *s) {{ {body} }}')
    command = ["g++", "-w", "-shared", "-fPIC", "-o", "liba.so", "api.cpp"]
    subprocess.run(command, cwd=root, check=True)
    return root / "liba.so", root / "api.h"


@LINUX_ONLY
@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("place", sorted(_PLACES))
@pytest.mark.parametrize("member", sorted(_TYPES))
def test_a_rename_never_hides_a_broken_client(
    tmp_path: Path, member: str, place: str, backend: str
) -> None:
    if not shutil.which(backend):
        pytest.skip(f"{backend} not found")
    before, old_type, after, new_type, store, read = _TYPES[member]
    old_record, old_path, new_record, new_path = _PLACES[place]
    leaves = old_path.rpartition(".")[2], new_path.rpartition(".")[2]
    sides = [
        _build(
            tmp_path / side,
            f"{names}\n{record.format(kind.format(leaf))}",
            f"return {read.format(f's->{path}')};",
        )
        for side, names, record, kind, leaf, path in (
            ("old", before, old_record, old_type, leaves[0], old_path),
            ("new", after, new_record, new_type, leaves[1], new_path),
        )
    ]
    old = sides[0][0].parent
    client = tmp_path / "client.cpp"
    client.write_text(
        f'#include "api.h"\nint main() {{ S s = {{}}; '
        f"{store.format(f's.{old_path}')}; return get(&s); }}\n"
    )
    exe = tmp_path / "client"
    command = ["g++", "-w", "-I", str(old), "-o", str(exe), str(client)]
    subprocess.run([*command, "-L", str(old), "-la"], check=True)
    results = [
        subprocess.run([str(exe)], env={"LD_LIBRARY_PATH": str(so.parent)}).returncode
        for so, _ in sides
    ]
    assert results[0] == 5
    keeps = results[1] == 5
    assert keeps is member.startswith("same_")

    result = compare(
        *(
            dump(
                so,
                headers=[header],
                public_headers=[header],
                version=header.parent.name,
                header_backend=backend,
            )
            for so, header in sides
        )
    )
    if not keeps:
        assert result.verdict is Verdict.BREAKING
    # Clang alone records no layout, so only an alternative's place is known. An
    # unnamed struct needs one, and is not read inside a record of another name.
    elif place in _PROVED[backend, member == "same_unnamed"]:
        assert result.verdict is Verdict.API_BREAK
        renamed = {
            (c.old_value, c.new_value)
            for c in result.changes
            if c.kind is ChangeKind.FIELD_RENAMED
        }
        assert renamed == {(old_path, new_path)}


# -- the proof on stated facts


def _names(
    *records: str, producer: str = "castxml", typedefs: dict[str, str] | None = None
) -> AbiSnapshot:
    return AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        ast_producer=producer,
        types=[
            RecordType(name=n.rpartition("::")[2], qualified_name=n, kind="struct")
            for n in records
        ],
        enums=[EnumType(name="E", qualified_name="ns::E")],
        typedefs_qualified=typedefs or {},
    )


def _same(
    old: AbiSnapshot,
    new: AbiSnapshot,
    spelling: str,
    identities: tuple[str, str] | None = None,
) -> bool:
    members = [
        TypeField(
            name=name,
            type=spelling,
            type_identities_fact=(
                None if identities is None else Fact.present((identities[side],))
            ),
        )
        for side, name in enumerate("pq")
    ]
    return MemberTypes(old, new).same(*members)


def test_a_bare_name_needs_one_meaning_on_both_sides() -> None:
    one, other, both = _names("a::T"), _names("b::T"), _names("a::T", "b::T")
    for spelling in ("T", "const T", "T *", "T[2]", "void (*)(T)", "Box<T>*"):
        boxed = "Box" in spelling
        names = [_names("a::T", "Box")] * 2 if boxed else [one, one]
        assert _same(*names, spelling), spelling
        assert not _same(one, other, spelling), spelling
        assert not _same(both, both, spelling), spelling
    # Resolved identities decide where the spelling cannot.
    assert _same(both, both, "T", ("a::T", "a::T"))
    assert not _same(both, both, "T", ("a::T", "b::T"))
    assert _same(one, one, "E")
    for spelling in ("", "[2]", "struct (unnamed struct:v.h#1)"):
        assert not _same(one, one, spelling), spelling


def test_a_typedef_is_followed_to_what_it_names() -> None:
    def names(target: str) -> AbiSnapshot:
        return _names("a::T", typedefs={"H": target, "G": "H"})

    for spelling in ("H", "H *", "G"):
        assert _same(names("T"), names("T"), spelling)
        assert not _same(names("T"), names("T *"), spelling)
        assert not _same(names("int"), names("float"), spelling)
    itself = _names(typedefs={"H": "struct H"})
    assert _same(itself, itself, "H *")


def test_two_typedefs_of_one_name_are_told_apart_by_the_class() -> None:
    def names(*targets: str) -> AbiSnapshot:
        aliases = zip(("lib::H", "lib::wide::H"), targets, strict=False)
        return _names("a::T", "a::W", typedefs=dict(aliases))

    both, of_t = names("T", "W"), ("a::T", "a::T")
    for spelling in ("H", "const H", "H *"):
        assert _same(both, both, spelling, of_t), spelling
        assert not _same(both, both, spelling), spelling
        assert not _same(both, both, spelling, ("a::T", "a::W")), spelling
        assert not _same(both, names("T", "T"), spelling, of_t), spelling
        # One of the two is no class itself, and nobody can say which is meant.
        for other in ("T *", "T[2]", "int", "Unseen"):
            mixed = names("T", other)
            assert not _same(mixed, mixed, spelling, of_t), (spelling, other)


def test_a_system_type_is_known_by_its_full_name() -> None:
    clang, castxml = _names(producer="clang"), _names()
    assert _same(clang, clang, "FILE *")
    assert _same(castxml, castxml, "std::string")
    # CastXML drops the scope, so nobody can say whose ``string`` this is.
    assert not _same(castxml, castxml, "string")
    assert _same(castxml, castxml, "string", ("std::string", "std::string"))


def test_offsets_are_forced_only_without_room() -> None:
    assert offsets_are_forced([32, 32], 64)
    assert offsets_are_forced([None], None)
    for sizes, extent in (([8, 8], 32), ([32, None], 64), ([32, 32], None)):
        assert not offsets_are_forced(sizes, extent)


def test_a_debug_type_of_another_scope_is_no_rename() -> None:
    def layout(name: str, scope: str) -> StructLayout:
        field = FieldInfo(name, "T", 0, 4, qualified_type_name=f"{scope}::T")
        return StructLayout(name="S", byte_size=4, fields=[field])

    def kinds(new: StructLayout) -> set[ChangeKind]:
        old = layout("p", "a")
        before, after = ({f.name: f for f in s.fields} for s in (old, new))
        return {c.kind for c in _removed_field_changes("S", before, after)}

    assert kinds(layout("q", "a")) == {ChangeKind.FIELD_RENAMED}
    assert kinds(layout("q", "b")) == {ChangeKind.STRUCT_FIELD_REMOVED}
