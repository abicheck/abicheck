# SPDX-License-Identifier: Apache-2.0
"""A signature that names a changed template through its aliases' targets.

The finding folds into the record's only when both sides' typedefs account for
both spellings. Any other edit in the same signature keeps it visible.
"""

from __future__ import annotations

import pytest

from abicheck.compare import finding_redundancy
from abicheck.compare.finding_redundancy import split_redundant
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
        # The record or its argument moved to another namespace.
        (f"({OLD})", f"(other::{NEW})"),
        ("(a::vec<float, fixed<8>>)", "(b::vec<float, fixed<16>>)"),
        ("(vec<float, a::fixed<8>>)", "(vec<float, b::fixed<16>>)"),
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


def _grown(name: str) -> Change:
    return Change(ChangeKind.TYPE_SIZE_CHANGED, name, "size", "8", "16")


def _field(owner: str, old: str, new: str) -> Change:
    kind = ChangeKind.TYPE_FIELD_TYPE_CHANGED
    return Change(kind, f"{owner}::next", "field type", old, new)


def _params(old: str | None, new: str | None) -> Change:
    return Change(ChangeKind.FUNC_PARAMS_CHANGED, "_Z1f", "parameters", old, new)


@pytest.mark.parametrize("sides", [None, MOVED])
@pytest.mark.parametrize(
    ("owner", "old", "new"),
    [("Node", "Node *", "struct Node *"), (ROOT, OLD, NEW), (ROOT, ROOT, ROOT)],
)
def test_a_record_does_not_explain_its_own_field(
    owner: str, old: str, new: str, sides: tuple[dict[str, str], ...] | None
) -> None:
    field = _field(owner, old, new)
    snaps = [_snap(str(i), side) for i, side in enumerate(sides or ())]
    assert split_redundant([field], *snaps) == ([field], [])
    assert field.caused_by_type is None


def test_a_field_respelled_with_another_record_is_folded_into_it() -> None:
    root, field = _grown(ROOT), _field("Holder", OLD, NEW)
    snaps = _snap("1", MOVED[0]), _snap("2", MOVED[1])
    assert split_redundant([root, field], *snaps) == ([root], [field])
    assert field.caused_by_type == ROOT


def test_a_folded_root_explains_nothing_and_later_roots_stay() -> None:
    """``Holder`` is itself a consequence, so its user names no kept root."""
    inner, field = _grown("Inner"), _field("Holder", "Inner", "struct Inner")
    later, user = _grown("Later"), _params("(Holder)", "(struct Holder)")
    kept, redundant = split_redundant([inner, field, later, user])
    assert kept == [inner, later, user]
    assert redundant == [field]


def test_a_folded_template_root_explains_no_respelling() -> None:
    inner, field = _grown("Inner"), _field(ROOT, "Inner", "struct Inner")
    user = _params(f"({OLD})", f"({NEW})")
    snaps = _snap("1", MOVED[0]), _snap("2", MOVED[1])
    assert split_redundant([inner, field, user], *snaps) == ([inner, user], [field])


@pytest.mark.parametrize("with_snapshots", [False, True])
@pytest.mark.parametrize(
    ("old", "new"), [(f"({OLD})", None), (None, f"({NEW})"), (f"({OLD})", f"({NEW})")]
)
def test_a_respelling_needs_both_values_and_both_snapshots(
    old: str | None, new: str | None, with_snapshots: bool
) -> None:
    root, use = _grown(ROOT), _params(old, new)
    snaps = (_snap("1", MOVED[0]), _snap("2", MOVED[1])) if with_snapshots else ()
    folded = bool(with_snapshots and old and new)
    expected = ([root], [use]) if folded else ([root, use], [])
    assert split_redundant([root, use], *snaps) == expected


def test_only_the_roots_a_finding_can_name_are_searched(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compiled: list[str] = []
    real = finding_redundancy._root_pattern

    def counted(name: str) -> object:
        compiled.append(name)
        return real(name)

    monkeypatch.setattr(finding_redundancy, "_root_pattern", counted)
    roots = [_grown(f"T{i}") for i in range(20)]
    uses = [_params("(T7 *)", "(struct T7 *)") for _ in range(3)]
    assert split_redundant([*roots, *uses]) == (roots, uses)
    assert compiled == ["T7"]


def test_order_and_kind_do_not_change_what_a_root_explains() -> None:
    """A removal naming the record is its own finding, and findings may come first."""
    root, use = _grown("T"), _params("(T)", "(struct T)")
    removed = Change(ChangeKind.FUNC_REMOVED, "_Z1g1T", "removed", "g(T)", None)
    throws = Change(ChangeKind.FUNC_NOEXCEPT_REMOVED, "_Z1h1T", "noexcept", "h(T)")
    changes = [removed, throws, use, root]
    assert split_redundant(changes) == ([root, removed, throws], [use])


def test_one_snapshot_proves_no_respelling() -> None:
    changes = [_grown(ROOT), _params(f"({OLD})", f"({NEW})")]
    assert split_redundant(changes, _snap("1", MOVED[0])) == (changes, [])
