# SPDX-License-Identifier: Apache-2.0
"""A signature that names a changed template through its aliases' targets.

The finding folds into the record's only when both sides' typedefs account for
both spellings. Any other edit in the same signature keeps it visible.
"""

from __future__ import annotations

import pytest
from hypothesis import given, strategies as st

from abicheck.compare import finding_redundancy
from abicheck.compare.finding_redundancy import split_redundant
from abicheck.model import AbiSnapshot, EnumType, RecordType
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


def _aliases(old: str, new: str, changed: str) -> tuple[dict[str, str], ...]:
    """``simd::native`` names *old*; *changed* is the typedef that moved."""
    return tuple({"simd::native": old, changed: t} for t in (new, new * 2))


@pytest.mark.parametrize(
    ("target", "changed", "folds"),
    [
        ("best", "simd::best", True),
        ("best", "best", True),
        ("detail::best", "simd::detail::best", True),
        ("simd::best", "simd::best", True),
        ("::simd::best", "simd::best", True),
        ("::best", "best", True),
        ("::best", "simd::best", False),
        ("best", "other::best", False),
        ("best", "simd::detail::best", False),
        ("detail::best", "other::detail::best", False),
    ],
)
def test_a_target_is_looked_up_from_the_scope_of_its_alias(
    target: str, changed: str, folds: bool
) -> None:
    sides = _aliases(target, "a", changed)
    found = _split("(vec<float, a>)", "(vec<float, aa>)", sides)
    assert found == ([ChangeKind.FUNC_PARAMS_CHANGED] if folds else [])


@pytest.mark.parametrize("hidden_by", ["alias", "record", "enum"])
def test_an_inner_declaration_hides_the_outer_alias(hidden_by: str) -> None:
    changes = [_grown(ROOT), _params("(vec<float, a>)", "(vec<float, aa>)")]
    snaps = [_snap(str(i), s) for i, s in enumerate(_aliases("best", "a", "best"))]
    for snap in snaps:
        if hidden_by == "alias":
            snap.declarations.typedefs_qualified["simd::best"] = "b"
        elif hidden_by == "record":
            snap.declarations.types.append(
                RecordType("best", "struct", qualified_name="simd::best")
            )
        else:
            snap.declarations.enums.append(EnumType("simd::best"))
    assert split_redundant(changes, *snaps) == (changes, [])


@pytest.mark.parametrize("aliases", [{"a::x": "y", "a::y": "x"}, {"a::x": "x"}])
def test_aliases_that_name_each_other_end(aliases: dict[str, str]) -> None:
    root = _grown("vec<a::x>")
    use = _params("(vec<1>)", "(vec<2>)")
    snaps = _snap("1", aliases), _snap("2", {**aliases, "a::z": "x"})
    assert split_redundant([root, use], *snaps) == ([root, use], [])


def test_an_old_snapshot_without_scopes_follows_its_chain() -> None:
    changes = [_grown("vec<native>"), _params("(vec<a>)", "(vec<b>)")]
    snaps = [_snap(t, {}) for t in ("a", "b")]
    for snap in snaps:
        snap.declarations.typedefs.update(native="best", best=snap.version)
    assert split_redundant(changes, *snaps) == (changes[:1], changes[1:])


@pytest.mark.parametrize(
    "written", ["struct a::{}", "::a::{}", "enum ::a::{}", "a::{}"]
)
@pytest.mark.parametrize("alias", ["simd::native", "native"])
def test_a_target_is_matched_however_it_names_its_record(
    written: str, alias: str
) -> None:
    sides = tuple({alias: written.format(name)} for name in ("A", "B"))
    root, use = _grown(f"vec<float, {alias}>"), _params("(vec<float, a::A>)", None)
    use.new_value = "(vec<float, a::B>)"
    snaps = _snap("1", sides[0]), _snap("2", sides[1])
    assert split_redundant([root, use], *snaps) == ([root], [use])


@pytest.mark.parametrize("target", ["::{}", "struct ::{}", ":: {}", "::n::{}"])
@pytest.mark.parametrize("added", ["", "::", "other::", "x::other::"])
def test_a_global_target_is_no_namesake_in_a_namespace(target: str, added: str) -> None:
    """``::A`` is one type; ``other::A`` moved for a reason of its own."""
    sides = tuple({"simd::native": target.format(name)} for name in ("A", "B"))
    inner = "n::" if "n::" in target else ""
    old, new = (f"(vec<float, {added}{inner}{name}>)" for name in ("A", "B"))
    folds = added in ("", "::")
    assert _split(old, new, sides) == [ChangeKind.FUNC_PARAMS_CHANGED] * folds


def test_a_member_of_a_template_is_no_global_name() -> None:
    """``::type`` after ``>`` belongs to the template, whatever ``type`` is."""
    root = _grown("vec<box<int>::type>")
    use = _params("(vec<box<int>a>)", "(vec<box<int>b>)")
    snaps = _snap("1", {"type": "a"}), _snap("2", {"type": "b"})
    assert split_redundant([root, use], *snaps) == ([root, use], [])


def test_an_elaborated_target_names_the_tag_and_no_alias() -> None:
    sides = _aliases("struct best", "a", "best")
    assert _split("(vec<float, a>)", "(vec<float, aa>)", sides) == []


@pytest.mark.parametrize("kind", ["record", "enum"])
@pytest.mark.parametrize("tag", ["native", "app::native"])
def test_a_bare_argument_that_may_be_a_type_is_no_alias(kind: str, tag: str) -> None:
    changes = [_grown("vec<native>"), _params("(vec<a>)", "(vec<b>)")]
    snaps = [_snap(t, {"simd::native": t}) for t in ("a", "b")]
    assert split_redundant(changes, *snaps) == (changes[:1], changes[1:])
    for snap in snaps:
        if kind == "record":
            snap.declarations.types.append(RecordType(tag, "struct"))
        else:
            snap.declarations.enums.append(EnumType(tag))
    assert split_redundant(changes, *snaps) == (changes, [])


_PART = st.sampled_from(["a", "b", "c"])
_FULL = st.lists(_PART, min_size=1, max_size=3).map("::".join)


class TestRootRespellingProperties:
    """The contract, over generated scopes, against a lookup written from scratch."""

    @staticmethod
    def _means(scope: list[str], name: str, aliases: dict[str, str]) -> str:
        """What *name* denotes, trying each enclosing scope from the inside."""
        for depth in range(len(scope), -1, -1):
            key = "::".join([*scope[:depth], name])
            if key in aliases:
                return aliases[key]
        return name

    @given(
        scope=st.lists(_PART, max_size=3),
        target=_FULL,
        others=st.sets(_FULL, max_size=4),
        edit=st.sampled_from(["", ", int", "*"]),
    )
    def test_a_signature_folds_exactly_when_lookup_reaches_the_moved_alias(
        self, scope: list[str], target: str, others: set[str], edit: str
    ) -> None:
        root = "::".join([*scope, "native"])
        # Every other alias moves too, each to a target of its own.
        sides = [
            {root: target, **{o: f"t{side}_{o.replace('::', '_')}" for o in others}}
            for side in ("1", "2")
        ]
        reached = [self._means(scope, target, side) for side in sides]
        other = sorted(others)[0] if others else "x"
        for name in {target, other}:
            spelled = [self._means(scope, name, side) for side in sides]
            changes = [
                _grown(f"vec<{root}>"),
                _params(f"(vec<{spelled[0]}>)", f"(vec<{spelled[1]}>{edit})"),
            ]
            snaps = [_snap(str(i), side) for i, side in enumerate(sides)]
            folds = spelled == reached and reached[0] != reached[1] and not edit
            expected = (changes[:1], changes[1:]) if folds else (changes, [])
            assert split_redundant(changes, *snaps) == expected
