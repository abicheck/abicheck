# SPDX-License-Identifier: Apache-2.0
"""A packing change is reported only when both sides' packing is established.

DWARF has no packed flag. A misaligned member proves ``packed`` and padding
proves a natural layout. The oracle is the attribute in the generated source.
"""

from __future__ import annotations

import itertools
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.declined_comparisons import declined_scope
from abicheck.compare.record_packing import PackingRow, proven_packing_rows
from abicheck.model.dwarf_facts import FieldInfo, StructLayout


def _layout(size: int, *members: tuple[int, int]) -> StructLayout:
    fields = [FieldInfo(f"m{i}", "t", o, n) for i, (o, n) in enumerate(members)]
    return StructLayout("R", size, fields=fields)


_REMOVED: PackingRow = ("struct_packing_changed", "R", "", "packed", "standard")
_ADDED: PackingRow = ("struct_packing_changed", "R", "", "standard", "packed")
_PACKED = _layout(3, (0, 1), (1, 2))


@pytest.mark.parametrize("row", [_REMOVED, _ADDED])
@pytest.mark.parametrize(
    ("other", "kept"),
    [
        (_layout(4, (0, 1), (2, 2)), True),  # an inner gap
        (_layout(4, (0, 2), (2, 1)), True),  # tail padding
        (_layout(3, (0, 2), (2, 1)), False),  # aligned by luck, still packed
        (_layout(2, (0, 2)), False),  # one member shows nothing
    ],
)
def test_the_unmarked_side_needs_padding(
    row: PackingRow, other: StructLayout, kept: bool
) -> None:
    sides = ({"n::R": _PACKED}, {"n::R": other})
    old, new = sides if row is _REMOVED else sides[::-1]
    with declined_scope() as declined:
        assert proven_packing_rows([row], old, new) == ([row] if kept else [])
    assert [d.entity for d in declined] == ([] if kept else ["R"])


_BARE = _layout(2, (0, 2))
_GAP = _layout(4, (0, 1), (2, 2))


def _bits(size: int, *members: tuple[int, int, int]) -> StructLayout:
    """Members as (byte offset, bit offset, width) in a unit of four bytes."""
    return StructLayout(
        "R", size, fields=[FieldInfo("m", "t", o, 4, b, w) for o, b, w in members]
    )


@pytest.mark.parametrize(
    ("layouts", "kept"),
    [
        ({}, False),  # no layout at all
        ({"a::R": _BARE, "b::R": _BARE}, False),  # two records, one name
        ({"a::R": _GAP, "b::R": _BARE}, False),
        ({"a::R": _GAP, "b::R": _GAP}, True),  # whichever is meant shows it
        ({"R": _layout(2, (0, 1), (1, 1))}, False),
        # Nothing is known behind a member of unknown size or place.
        ({"R": StructLayout("R", 8, fields=[FieldInfo("m", "t", 0, None)])}, False),
        ({"R": StructLayout("R", 8, fields=[FieldInfo("m", "t", None, 1)])}, False),
        ({"R": _bits(4, (0, 0, 3), (0, 3, 5))}, True),  # three bytes unused
        ({"R": _bits(1, (0, 0, 3), (0, 3, 5))}, False),  # none unused
    ],
)
def test_a_change_needs_the_padding_of_every_record_it_may_mean(
    layouts: dict[str, StructLayout], kept: bool
) -> None:
    with declined_scope() as declined:
        rows = proven_packing_rows([_REMOVED], {}, layouts)
    assert rows == ([_REMOVED] if kept else [])
    assert [d.entity for d in declined] == ([] if kept else ["R"])


def test_other_rows_pass_through() -> None:
    other: PackingRow = ("toolchain_flag_drift", "R", "", "packed", None)
    assert proven_packing_rows([other], {}, {"R": _BARE}) == [other]


@pytest.mark.integration
@pytest.mark.skipif(platform.system() != "Linux", reason="builds ELF with DWARF")
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_no_debug_only_comparison_invents_a_packing_change(
    tmp_path: Path, compiler: str
) -> None:
    """Every ordered pair of three-member records, packed or not on each side."""
    if shutil.which(compiler) is None:
        pytest.skip(f"{compiler} is not installed")
    from abicheck.service import CompareRequest, InputSpec, run_compare_request

    shapes = [
        (order, attribute)
        for order in sorted(set(itertools.permutations(("char", "short", "int"))))
        for attribute in ("", "__attribute__((packed)) ")
    ]
    named = {
        f"R{i}_{j}": (a, b) for i, a in enumerate(shapes) for j, b in enumerate(shapes)
    }
    libraries = []
    for side in (0, 1):
        source = tmp_path / f"side{side}.c"
        source.write_text(
            "".join(
                f"struct {both[side][1]}{name} {{ "
                + " ".join(f"{t} {t}_;" for t in both[side][0])
                + f" }};\nint use_{name}(struct {name} *p) {{ return !p; }}\n"
                for name, both in named.items()
            ),
            encoding="utf-8",
        )
        library = tmp_path / str(side) / "libr.so"
        library.parent.mkdir()
        subprocess.run(
            [compiler, "-g", "-shared", "-fPIC", source, "-o", library], check=True
        )
        libraries.append(InputSpec(path=library))
    result = run_compare_request(CompareRequest(*libraries)).diff
    told = {
        c.symbol: (c.old_value, c.new_value)
        for c in result.changes
        if c.kind.value == "struct_packing_changed"
    }
    changed = {n for n, ((_, a), (_, b)) in named.items() if bool(a) != bool(b)}
    assert told.keys() <= changed
    assert all((told[n][0] == "packed") is bool(named[n][0][1]) for n in told)
    # Every packing change of an unchanged member order is still reported,
    # except int-short-char: packed, its members stay aligned.
    same = {n for n in changed if named[n][0][0] == named[n][1][0]}
    aligned = {n for n in same if named[n][0][0] == ("int", "short", "char")}
    assert same - aligned <= told.keys()
    assert len(aligned) == 2
