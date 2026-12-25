# SPDX-License-Identifier: Apache-2.0
"""A union's alternatives are told apart by name and type, never by place.

Bug class ``classification.source_only_change_scored_as_binary_break``: a
renamed alternative was reported as one removed and one added (a binary
break), and a new first alternative, which changes what ``{value}`` writes,
was not reported at all.

The small domain is every union of up to three members over four types against
every reordering, rename, removal and addition of it, in each of the three
shapes a header can give a union. The oracle counts: members that leave and
arrive are paired per type, and ``{1}`` is encoded with ``struct.pack``.
"""

from __future__ import annotations

import itertools
import shutil
import struct
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    ScopeOrigin,
    TypeField,
    Visibility,
)
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from abiforge.checkers.abicheck import snapshot

_FORMAT = {"int": "<i", "float": "<f", "double": "<d", "long": "<q"}


def _header_record(**parts) -> RecordType:
    return RecordType(**parts, source_header="v.h", origin=ScopeOrigin.PUBLIC_HEADER)


#: The library takes the record, so its declaration is part of the contract.
_USE = Function(
    name="use",
    mangled="use",
    return_type="int",
    params=[Param(name="v", type="V *")],
    visibility=Visibility.PUBLIC,
    is_extern_c=True,
)
_Members = tuple[tuple[str, str], ...]


def _record(shape: str, members: _Members) -> RecordType:
    fields = [TypeField(name=n, type=t, offset_bits=0) for n, t in members]
    if shape == "union":
        return _header_record(
            name="V", kind="union", is_union=True, size_bits=64, fields=fields
        )
    group = EmbeddedAggregate(
        "union", tuple(EmbeddedAggregateMember(n, t, None) for n, t in members)
    )
    if shape == "embedded":
        return _header_record(
            name="V",
            kind="struct",
            size_bits=64,
            fields=[TypeField(name="u", type="union (unnamed)", offset_bits=0)],
            embedded_aggregates={"u": group},
        )
    return _header_record(
        name="V",
        kind="struct",
        size_bits=64,
        fields=fields,
        anonymous_aggregates={"0": group},
    )


def _compare(shape: str, old: _Members, new: _Members):
    return compare(
        *(
            AbiSnapshot(
                library="l",
                version=version,
                types=[_record(shape, members)],
                functions=[_USE],
                from_headers=True,
            )
            for version, members in (("1", old), ("2", new))
        )
    )


def _edits() -> list[tuple[_Members, _Members]]:
    out = []
    for size in (1, 2, 3):
        for types in itertools.product(("int", "float", "double"), repeat=size):
            old = tuple(zip("abc", types))
            pool = [*old, ("n", types[0]), ("m", "long")]
            for count in range(1, size + 1):
                out += [(old, new) for new in itertools.permutations(pool, count)]
    return out


def _expected(old: _Members, new: _Members) -> Counter[ChangeKind]:
    names = {n for n, _ in old} & {n for n, _ in new}
    gone = Counter(t for n, t in old if n not in names)
    come = Counter(t for n, t in new if n not in names)
    renamed = gone & come
    counts = Counter(
        {
            ChangeKind.FIELD_RENAMED: renamed.total(),
            ChangeKind.UNION_FIELD_REMOVED: (gone - renamed).total(),
            ChangeKind.UNION_FIELD_ADDED: (come - renamed).total(),
        }
    )
    first, kind = old[0]
    survives = first in names or kind in renamed
    bytes_of = [struct.pack(_FORMAT[side[0][1]], 1) for side in (old, new)]
    counts[ChangeKind.UNION_FIRST_MEMBER_CHANGED] = int(
        survives and bytes_of[0] != bytes_of[1]
    )
    return +counts


_READ = {
    ChangeKind.FIELD_RENAMED,
    ChangeKind.UNION_FIELD_REMOVED,
    ChangeKind.UNION_FIELD_ADDED,
    ChangeKind.UNION_FIRST_MEMBER_CHANGED,
}


@pytest.mark.parametrize("shape", ("union", "embedded"))
def test_every_small_union_edit(shape: str) -> None:
    edits = _edits()
    assert len(edits) > 500
    for old, new in edits:
        found = Counter(
            c.kind for c in _compare(shape, old, new).changes if c.kind in _READ
        )
        assert found == _expected(old, new), (old, new)


@pytest.mark.parametrize("shape", ("union", "embedded", "anonymous"))
def test_only_the_first_place_matters(shape: str) -> None:
    old = (("i", "int"), ("f", "float"), ("d", "double"))
    for new in itertools.permutations(old):
        result = _compare(shape, old, new)
        found = [c for c in result.changes if c.kind in _READ]
        if new[0] == old[0]:
            assert not found, new
            continue
        assert [c.kind for c in found] == [ChangeKind.UNION_FIRST_MEMBER_CHANGED], new
        assert (found[0].old_value, found[0].new_value) == ("i", new[0][0])
        assert result.verdict is Verdict.COMPATIBLE_WITH_RISK


@pytest.mark.parametrize("shape", ("union", "embedded"))
def test_a_rename_is_a_source_break(shape: str) -> None:
    result = _compare(
        shape,
        (("i", "int"), ("f", "float")),
        (("i", "int"), ("real", "float")),
    )
    assert result.verdict is Verdict.API_BREAK
    (change,) = result.changes
    assert change.new_value in ("real", "u.real")


def test_a_bitfield_of_another_width_is_no_rename() -> None:
    def union(name: str, width: int) -> RecordType:
        return _header_record(
            name="V",
            kind="union",
            is_union=True,
            size_bits=32,
            fields=[
                TypeField(
                    name=name,
                    type="int",
                    offset_bits=0,
                    is_bitfield=True,
                    bitfield_bits=width,
                )
            ],
        )

    old, new = (
        AbiSnapshot(library="l", version="1", types=[t], from_headers=True)
        for t in (union("a", 3), union("b", 5))
    )
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.UNION_FIELD_REMOVED in kinds
    assert ChangeKind.FIELD_RENAMED not in kinds


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("place", ("named", "embedded", "anonymous"))
def test_a_client_initializes_another_member(
    tmp_path: Path, backend: str, place: str
) -> None:
    """The oracle is what ``{1}`` compiled against each header stores."""
    if any(shutil.which(tool) is None for tool in ("gcc", backend)):
        pytest.skip(f"requires gcc and {backend}")
    header, client = {
        "named": ("union V {{ {} }};", "union V v = {1};"),
        "embedded": ("struct V {{ union {{ {} }} u; }};", "struct V v = {{1}};"),
        "anonymous": ("struct V {{ union {{ {} }}; }};", "struct V v = {{1}};"),
    }[place]
    snapshots, stored = [], []
    for side, members in (
        ("1", "int i; float f;"),
        ("2", "float f; int i;"),
        ("3", "int i; unsigned f;"),
    ):
        root = tmp_path / side
        root.mkdir()
        api = root / "v.h"
        tag = "union" if place == "named" else "struct"
        api.write_text(f"{header.format(members)}\nint use(const {tag} V *v);\n")
        (root / "v.c").write_text(
            f'#include "v.h"\nint use(const {tag} V *v) {{ return v != 0; }}\n'
        )
        (root / "c.c").write_text(
            f'#include <stdio.h>\n#include "v.h"\nint main(void) {{ {client}'
            " return !fwrite(&v, sizeof v, 1, stdout); }\n"
        )
        lib = root / "libv.so"
        for args in (
            ["-shared", "-fPIC", "-o", str(lib), "v.c"],
            ["-o", "client", "c.c"],
        ):
            subprocess.run(["gcc", *args], cwd=root, check=True)
        stored.append(
            subprocess.run(
                [str(root / "client")], check=True, capture_output=True
            ).stdout
        )
        snapshots.append(
            snapshot(
                lib, [api], version=side, is_cxx=False, backend=backend, gcc_options=""
            )
        )
    assert stored[0] != stored[1] and stored[0] == stored[2]
    swapped = compare(snapshots[0], snapshots[1])
    assert [c.kind for c in swapped.changes] == [ChangeKind.UNION_FIRST_MEMBER_CHANGED]
    kept = compare(snapshots[0], snapshots[2])
    assert ChangeKind.UNION_FIRST_MEMBER_CHANGED.value not in {
        c.kind.value for c in kept.changes
    }
