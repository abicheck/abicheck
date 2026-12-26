# SPDX-License-Identifier: Apache-2.0
"""Uses of a kept name that no declaration record shows, on plain snapshots."""

from __future__ import annotations

import json

import pytest

from abicheck.checker import compare
from abicheck.compare.constant_variables import lost_constant_expression
from abicheck.compare.same_type_slots import ResolvedSlots
from abicheck.compare.type_identity_changes import identity_change
from abicheck.model import AbiSnapshot, Fact, RecordType, source_name_table as keys
from abicheck.model.identity import EntityId, EntityKind, Namespace

_MODELLED = {
    keys.SCOPE_NAMES_MODELLED: "",
    keys.EVALUATION_MODELLED: "",
    keys.TEMPLATES_MODELLED: keys.HEADS_MODELLED,
}


def _class(space: str, rows: dict[str, str]) -> AbiSnapshot:
    """``struct S`` in *space* with *rows* about it; ``a::S`` always names it."""
    record = RecordType(
        name="S",
        kind="struct",
        size_bits=32,
        alignment_bits=32,
        qualified_name=f"{space}::S",
        entity_id=EntityId((Namespace(space),), EntityKind.TYPE, "S"),
        bases=[],
        virtual_bases=[],
        vtable=[],
    )
    table = {**_MODELLED, **{k.format(space): v for k, v in rows.items()}}
    if space != "a":
        table[f"{keys.SCOPE_NAME}a::S"] = json.dumps([f"{space}::S"])
    return AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        types=[record],
        cxx_source_names=table,
    )


def _member(space: str, params: str = "(int)", access: str = "public") -> str:
    return json.dumps([["function", f"{space}::P", "f", params, "", access]])


_USING = keys.USING + "{}::S::f"
_DELETED = keys.DELETED + "{}::S::operator new(unsigned long)"
_FRIEND = keys.FRIEND + "{}::S"
_BASES = keys.NONPUBLIC_BASES + "{}::S"


@pytest.mark.parametrize(
    ("old", "new", "kept"),
    [
        ({}, {}, True),
        ({_DELETED: "a::S::operator new\n"}, {_DELETED: "b::S::operator new\n"}, True),
        ({}, {_DELETED: "b::S::operator new\n"}, False),
        ({_DELETED: "a::S::operator new\n"}, {}, True),
        ({_FRIEND: '["Peer"]'}, {_FRIEND: '["Peer"]'}, True),
        ({_FRIEND: '["Peer"]'}, {}, False),
        ({_FRIEND: '["Peer"]'}, {_FRIEND: '["Other"]'}, False),
        ({}, {_FRIEND: '["Peer"]'}, True),
        ({_USING: _member("Q")}, {_USING: _member("Q")}, True),
        # Plain lookup finds the member of a public base.
        ({_USING: _member("Q")}, {}, True),
        ({_USING: _member("Q")}, {_BASES: '["Q::P"]'}, False),
        ({_USING: _member("Q", access="protected")}, {}, False),
        ({_USING: _member("Q")}, {keys.HIDDEN + "{}::S::f": _member("Q")}, False),
        # The class's own declaration serves the same call.
        (
            {_USING: _member("Q")},
            {_BASES: '["Q::P"]', keys.OWN + "{}::S::f": '["(int)"]'},
            True,
        ),
        (
            {_USING: _member("Q")},
            {_BASES: '["Q::P"]', keys.OWN + "{}::S::f": '["(long)"]'},
            False,
        ),
    ],
)
def test_a_moved_class_is_kept_with_every_use(
    old: dict[str, str], new: dict[str, str], kept: bool
) -> None:
    result = compare(_class("a", old), _class("b", new))
    (removed,) = [c for c in result.changes if c.kind.value == "type_removed"]
    assert (removed.modulation_rule == "removed.name_kept") == kept


@pytest.mark.parametrize(
    ("before", "after", "lost"),
    [
        ("constexpr", "constexpr", False),
        ("constexpr", "const int", False),
        ("constexpr", "const unsigned long", False),
        ("constexpr", "const a::E", False),
        ("constexpr", "const double", True),
        ("constexpr", "const a::S", True),
        ("constexpr", "const int[2]", True),
        ("constexpr", "const char *const", True),
        ("constexpr", "const ", True),
        # No row: another detector has the removal or the lost ``const``.
        ("constexpr", None, False),
        ("const double", "const double", False),
        (None, "const double", False),
    ],
)
def test_which_constants_a_constant_expression_reads(
    before: str | None, after: str | None, lost: bool
) -> None:
    """The answers are [expr.const]'s, not the implementation's word list."""
    assert lost_constant_expression(before, after, {"a::E"}) == lost


@pytest.mark.parametrize("written", ["{}", "{} *", "const {} &", "V<{}>"])
@pytest.mark.parametrize("name", ["S", "SP", "xS", "S_"])
def test_an_alias_is_not_the_type_its_name_contains(name: str, written: str) -> None:
    text = written.format(name)
    pair = identity_change(
        text, text, Fact.present(("one::S",)), Fact.present(("two::S",))
    )
    if name == "S":
        assert pair == (written.format("one::S"), written.format("two::S"))
    else:
        assert pair is None


def _aliased(target: str, inline: dict[str, str]) -> AbiSnapshot:
    return AbiSnapshot(
        library="lib.so",
        version="1",
        cxx_source_names={keys.NAMESPACE_TYPES + k: v for k, v in inline.items()},
        resolved_slot_types={"typedef\ta::P": target, "return\tf": target},
    )


@pytest.mark.parametrize("suffix", ["", " *", "[4]"])
@pytest.mark.parametrize(
    ("old", "new", "alias_reports"),
    [
        (("S", {}), ("a::S", {}), True),
        (("a::S", {}), ("a::S", {}), False),
        # Another version is told where built code meets it.
        (("a::v1::S", {"a::v1": '["S"]'}), ("a::v2::S", {"a::v2": '["S"]'}), False),
        (("a::S", {"a::v1": '["S"]'}), ("a::S", {"a::v2": '["S"]'}), False),
    ],
)
def test_one_finding_tells_what_an_alias_names(
    old: tuple[str, dict[str, str]],
    new: tuple[str, dict[str, str]],
    alias_reports: bool,
    suffix: str,
) -> None:
    slots = ResolvedSlots(*(_aliased(t + suffix, rows) for t, rows in (old, new)))
    assert slots.retargeted("typedef\ta::P") == alias_reports
    through_alias = slots.resolved_change(("return", "f"), "P", "P")
    changed = old != new
    assert (through_alias is not None) == (changed and not alias_reports)


@pytest.mark.known_gap_canary
def test_canary_a_dropped_friend_class_in_place_is_silent() -> None:
    """Known gap (docs/contribute/known-gaps.md, "A dropped `friend class` of a
    class that stayed"): fails once a finding for the lost grant exists."""
    result = compare(_class("a", {_FRIEND: '["Peer"]'}), _class("a", {}))
    assert result.changes == []
