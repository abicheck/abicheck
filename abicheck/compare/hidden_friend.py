# SPDX-License-Identifier: Apache-2.0
"""The hidden-friend transition of one function both sides declare."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from ..diff_helpers import bool_transition
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.identity import EntityId

__all__ = ["hidden_friend_changes"]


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

    Both sides declare the function here, so a lost friend declaration only
    makes it visible to ordinary lookup as well: argument-dependent lookup
    still finds it and no call is lost.

    ``caused_by_type`` carries the befriending class's qualified name (the
    side that is/was actually a hidden friend) so surface classification can
    key demotion off the *owner's* header origin rather than unconditionally
    retaining every hidden-friend finding (``surface.py``).
    """
    owner = new.hidden_friend_owner if new.is_hidden_friend else old.hidden_friend_owner
    changes = bool_transition(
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
    for change in changes:
        if change.kind is ChangeKind.HIDDEN_FRIEND_REMOVED:
            change.effective_verdict = Verdict.COMPATIBLE
            change.modulation_rule = "hidden_friend_removed.still_declared"
            change.modulation_reason = (
                "The function is still declared with the same signature, now at "
                "namespace scope, where argument-dependent lookup finds it too."
            )
    return changes
