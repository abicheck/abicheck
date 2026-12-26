# SPDX-License-Identifier: Apache-2.0
"""One finding for a namespace that is no longer inline.

``source_scopes`` names the namespace and lists what its users lose.
``short_names`` looks each short name up on both sides, and also sees names two
namespaces offer at once. Where both see the same edit, the namespace's own
finding is the one to keep. A name that finds another version with the same
contract and layout is no finding at all.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..model.change_catalog.kinds import ChangeKind
from .declared_scopes import scope_lookup
from .short_names import short_name_changes
from .source_scopes import diff_source_scopes
from .version_namespaces import VersionedNames

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change

__all__ = ["unstated_short_name_changes"]


def unstated_short_name_changes(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    """The short-name findings no namespace's own finding covers."""
    found = list(short_name_changes(old, new))
    if not any(c.kind is ChangeKind.USING_DECLARATION_REMOVED for c in found):
        yield from found
        return
    namespaces = [
        change
        for change in diff_source_scopes(old, new)
        if change.old_value == f"inline namespace {change.symbol}"
    ]
    before, after = scope_lookup(old), scope_lookup(new)
    versions = VersionedNames(before, after, (old, new)) if before and after else None
    for change in found:
        if (
            versions is not None
            and change.kind is ChangeKind.USING_DECLARATION_REMOVED
            and change.new_value is not None
            and versions.agrees(change.symbol)
        ):
            continue
        if not any(_covers(namespace, change) for namespace in namespaces):
            yield change


def _covers(namespace: Change, change: Change) -> bool:
    if change.kind is not ChangeKind.USING_DECLARATION_REMOVED:
        return False
    if change.new_value is not None:
        # The short name went from this namespace's declaration to another's.
        scope = namespace.symbol.split("::")
        return str(change.old_value).split("::")[: len(scope)] == scope
    # A graded finding says that every name is still found.
    outer = namespace.symbol.rpartition("::")[0]
    return namespace.effective_verdict is None and (
        change.symbol == outer if outer else "::" not in change.symbol
    )
