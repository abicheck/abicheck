# SPDX-License-Identifier: Apache-2.0
"""A signature that names a changed template through its aliases' targets.

The finding folds into the record's only when both sides' typedefs account for
both spellings. Any other edit in the same signature keeps it visible.
"""

from __future__ import annotations

import pytest

from abicheck.compare.finding_redundancy import root_type_name, split_redundant
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind

ROOT = "vec<float, simd::native>"
OLD, NEW = "simd::vec<float, simd::fixed<8> >", "simd::vec<float, simd::fixed<16> >"
MOVED = ({"simd::native": "fixed<8>"}, {"simd::native": "fixed<16>"})


def _snap(version: str, typedefs: dict[str, str]) -> AbiSnapshot:
    snap = AbiSnapshot(library="lib.so", version=version)
    snap.declarations.typedefs_qualified = dict(typedefs)
    return snap


def _split(
    old: str, new: str, sides: tuple[dict[str, str], dict[str, str]] = MOVED
) -> list[ChangeKind]:
    root = Change(ChangeKind.TYPE_SIZE_CHANGED, ROOT, "size", "256", "512")
    use = Change(ChangeKind.FUNC_PARAMS_CHANGED, "_Z1f", "parameters", old, new)
    _, redundant = split_redundant(
        [root, use], _snap("1", sides[0]), _snap("2", sides[1])
    )
    return [c.kind for c in redundant]


@pytest.mark.parametrize("around", ["({})", "({} const&, int)", "(int, {}*, {})"])
def test_a_signature_that_moved_with_its_record_is_folded(around: str) -> None:
    old, new = around.replace("{}", OLD), around.replace("{}", NEW)
    assert _split(old, new) == [ChangeKind.FUNC_PARAMS_CHANGED]


def test_an_alias_of_an_alias_is_followed() -> None:
    old, new = ({"simd::native": "simd::best", "simd::best": t} for t in ("a", "b"))
    names = "(vec<float, a>)", "(vec<float, b>)"
    assert _split(*names, (old, new)) == [ChangeKind.FUNC_PARAMS_CHANGED]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f"({OLD})", f"({NEW}, int)"),
        (f"({OLD})", f"({NEW}*)"),
        (f"({OLD}, int)", f"({NEW}, long)"),
        # Another specialization, on one side or on both.
        (f"({OLD})", "(simd::vec<float, simd::fixed<32> >)"),
        (f"({OLD.replace('float', 'int')})", f"({NEW.replace('float', 'int')})"),
        (f"({NEW})", f"({OLD})"),
        # A longer name that only ends or begins like the record's.
        (f"({OLD.replace('vec', 'myvec')})", f"({NEW.replace('vec', 'myvec')})"),
    ],
)
def test_an_edit_of_the_function_itself_stays(old: str, new: str) -> None:
    assert _split(old, new) == []


@pytest.mark.parametrize(
    "sides",
    [
        ({}, {}),
        (MOVED[0], {}),
        # The alias kept its target, so the two spellings differ otherwise.
        (MOVED[0], MOVED[0]),
        # A cycle resolves to nothing.
        ({"simd::native": "simd::native"}, {"simd::native": "simd::native"}),
    ],
)
def test_an_alias_that_explains_nothing_folds_nothing(
    sides: tuple[dict[str, str], dict[str, str]],
) -> None:
    assert _split(f"({OLD})", f"({NEW})", sides) == []


@pytest.mark.parametrize(
    ("symbol", "root"),
    [
        (ROOT, ROOT),
        (f"simd::{ROOT}::data", f"simd::{ROOT}"),
        ("n::R::a", "n::R"),
        ("R::a", "R"),
        ("R", "R"),
    ],
)
def test_template_arguments_do_not_split_a_field_symbol(symbol: str, root: str) -> None:
    change = Change(ChangeKind.TYPE_FIELD_TYPE_CHANGED, symbol, "field")
    assert root_type_name(change) == root
