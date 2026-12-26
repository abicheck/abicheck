# SPDX-License-Identifier: Apache-2.0
"""The hidden-friend transition of one function both sides declare."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..diff_cxx_rules import itanium_qualified_name
from ..diff_helpers import bool_transition, make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.surface_facts import is_binary_exported
from .class_ancestry import derives

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change
    from ..model.identity import EntityId

__all__ = ["finish_friend_changes", "hidden_friend_changes"]


class _Declared(Protocol):
    """What a compared function signature says about friendship."""

    @property
    def is_hidden_friend(self) -> bool | None: ...
    @property
    def hidden_friend_owner(self) -> str | None: ...


def hidden_friend_changes(
    mangled: str,
    name: str,
    old: _Declared,
    new: _Declared,
    entity_id: EntityId | None,
) -> list[Change]:
    """Emit a change if the hidden-friend status transitioned.

    Hidden-friend transitions: an in-class ``friend`` declaration was
    added or removed across versions. Tri-state — skip when either
    side's snapshot did not record the flag (e.g. DWARF-only path or
    an older snapshot). Called both from the public-symbol pairing (a
    friend with an out-of-line definition, i.e. a real exported symbol)
    and from ``diff_inline_hidden_friends`` below for an inline-only
    friend that keeps the same mangled key on both sides but is HIDDEN
    on at least one — the public pairing never sees that case at all.

    :func:`finish_friend_changes` grades the loss, with the declarations.

    ``caused_by_type`` carries the befriending class's qualified name (the
    side that is/was actually a hidden friend) so surface classification can
    key demotion off the *owner's* header origin rather than unconditionally
    retaining every hidden-friend finding (``surface.py``).
    """
    owner = new.hidden_friend_owner if new.is_hidden_friend else old.hidden_friend_owner
    return bool_transition(
        old.is_hidden_friend,
        new.is_hidden_friend,
        mangled,
        skip_none=True,
        added=(
            ChangeKind.HIDDEN_FRIEND_ADDED,
            f"Function became an in-class friend declaration: {name}",
        ),
        added_values=("non-friend", "hidden friend"),
        removed=(
            ChangeKind.HIDDEN_FRIEND_REMOVED,
            f"Function is no longer an in-class friend declaration: {name}",
        ),
        removed_values=("hidden friend", "non-friend"),
        caused_by_type=owner,
        entity_id=entity_id,
    )


def _same_template(name: str, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether *name* is a function template declared as before, whose body
    the new headers hold."""
    tables = [snap.cxx_source_names or {} for snap in (old, new)]
    row = keys.TEMPLATE_FUNCTION + name
    return (
        row in tables[0]
        and tables[0][row] == tables[1].get(row)
        and keys.TEMPLATE_BODIES + name in tables[1]
    )


def _grade_a_hidden_function(
    change: Change, function: Function, new: AbiSnapshot
) -> None:
    """A function only a friend declaration names now is not found by its
    qualified name. An operator is written without one."""
    known = itanium_qualified_name(function.mangled)
    if known is None or "operator" in function.name:
        return
    scope, _, leaf = known.rpartition("::")
    declared = (new.enum_using_bindings or {}).get(scope)
    if declared is not None and leaf not in declared:
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = "hidden_friend_added.no_other_declaration"
        change.modulation_reason = (
            f"No declaration of {known} is left in its namespace, so only a call "
            "with an argument of the class finds it."
        )


def finish_friend_changes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each friend that is still declared graded, and with the
    friends that went to another class.

    A friend declared at namespace scope now is visible to ordinary lookup as
    well, and argument-dependent lookup finds it as before: no call is lost,
    provided a caller can still link it. One without its inline body and
    without an export cannot be called at all.
    """
    before, after = old.function_map, new.function_map
    # CastXML leaves out a namespace while it is inline.
    written = keys.without_inline_namespaces(
        keys.family_rows(old.cxx_source_names or {}, keys.INLINE_NAMESPACE)
    )
    for change in changes:
        if change.kind is ChangeKind.HIDDEN_FRIEND_ADDED and change.symbol in before:
            _grade_a_hidden_function(change, after[change.symbol], new)
        if change.kind is not ChangeKind.HIDDEN_FRIEND_REMOVED:
            continue
        kept = after.get(change.symbol)
        if kept is None or kept.is_deleted:
            continue
        if (
            kept.is_inline
            or is_binary_exported(kept)
            or _same_template(kept.mangled, old, new)
        ):
            change.effective_verdict = Verdict.COMPATIBLE
            change.modulation_rule = "hidden_friend_removed.still_declared"
            change.modulation_reason = (
                "The function is still declared with the same signature, now at "
                "namespace scope, where argument-dependent lookup finds it too."
            )
    return changes + [
        make_change(
            ChangeKind.HIDDEN_FRIEND_REMOVED,
            symbol=symbol,
            name=friend.name,
            description=f"{friend.name} is a hidden friend of "
            f"{kept.hidden_friend_owner} now and no longer of "
            f"{friend.hidden_friend_owner}: an argument of that class alone "
            "does not find it",
            old_value=friend.hidden_friend_owner,
            new_value=kept.hidden_friend_owner,
            caused_by_type=friend.hidden_friend_owner,
            entity_id=friend.entity_id,
        )
        for symbol, friend in sorted(before.items())
        if friend.is_hidden_friend
        and (kept := after.get(symbol)) is not None
        and kept.is_hidden_friend
        and friend.hidden_friend_owner
        and kept.hidden_friend_owner
        and written(friend.hidden_friend_owner) != written(kept.hidden_friend_owner)
        # The friends of a base are found through its derived class.
        and not derives(
            {t.qualified_name or t.name: t for t in new.declarations.types},
            friend.hidden_friend_owner,
            kept.hidden_friend_owner,
        )
    ]
