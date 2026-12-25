# SPDX-License-Identifier: Apache-2.0
"""What a scope stops offering: an inline namespace's names, a friendship.

Reads the :data:`~abicheck.model.source_name_table.INLINE_NAMESPACE` and
``FRIEND_CLASS`` rows for ``compare/source_names``. A table from before those
families were collected proves nothing about either.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability

if TYPE_CHECKING:
    from ..model.change import Change
    from .source_name_side import SourceNameSide

__all__ = ["finding", "inline_namespaces_lost", "withdrawn_friends"]


def finding(
    kind: ChangeKind, symbol: str, description: str, old: str | None, new: str | None
) -> Change:
    return make_change(
        kind,
        symbol=symbol,
        name=symbol,
        description=description,
        old_value=old,
        new_value=new,
        **public_reachability(True),
    )


def _modelled(*sides: SourceNameSide) -> bool:
    return all(keys.SCOPES_MODELLED in side.table for side in sides)


def _offered(side: SourceNameSide) -> set[str]:
    """Every qualified name the headers let a caller spell."""
    names = {*side.declared, *side.rows(keys.USING)}
    inline = sorted(side.rows(keys.INLINE_NAMESPACE), key=len, reverse=True)
    # The deepest first: ``a::v1::w2::f`` is ``a::v1::f`` and so ``a::f``.
    for namespace in inline:
        parent, _, _ = namespace.rpartition("::")
        prefix = f"{namespace}::"
        names |= {
            f"{parent}::{name[len(prefix) :]}" if parent else name[len(prefix) :]
            for name in names
            if name.startswith(prefix)
        }
    return names


def inline_namespaces_lost(
    old: SourceNameSide, new: SourceNameSide
) -> Iterator[Change]:
    """Namespaces that stay but whose parent no longer offers their names.

    Naming the namespace selects its declarations as before, so no symbol
    changed: only the shorter spelling is gone."""
    if not _modelled(old, new):
        return
    gone = old.rows(keys.INLINE_NAMESPACE).keys() - new.rows(keys.INLINE_NAMESPACE)
    if not gone:
        return
    offered = _offered(new)
    directives = new.rows(keys.USING_DIRECTIVE)
    for namespace in sorted(gone):
        parent, _, leaf = namespace.rpartition("::")
        if any(
            f"{parent or '::'} {named}" in directives for named in (namespace, leaf)
        ):
            continue
        prefix = f"{namespace}::"
        lost = sorted(
            short
            for name in old.declared
            if name.startswith(prefix)
            and name in new.declared
            and "::" not in (rest := name[len(prefix) :])
            and (short := f"{parent}::{rest}" if parent else rest) not in offered
        )
        if lost:
            yield finding(
                ChangeKind.USING_DECLARATION_REMOVED,
                parent or namespace,
                f"{', '.join(lost)} can no longer be spelled without {leaf}: "
                f"{namespace} is not an inline namespace any more",
                f"inline namespace {namespace}",
                f"namespace {namespace}",
            )


def _in_library(side: SourceNameSide, name: str) -> bool:
    """Whether the library exports a member of class *name*, which makes the
    class the library's own rather than one a caller defines."""
    encoded = "".join(f"{len(part)}{part}" for part in name.split("::"))
    return any(encoded in symbol for symbol in side.exports)


def withdrawn_friends(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """Friendships a caller's own class could have relied on.

    A befriended class the headers or the library define is the library's own
    code, which was rebuilt with the change."""
    if not _modelled(old, new):
        return
    after = new.rows(keys.FRIEND_CLASS)
    for row, defined in sorted(old.rows(keys.FRIEND_CLASS).items()):
        owner, _, friend = row.partition(" ")
        if row in after or defined == "defined" or owner not in new.types:
            continue
        if friend in new.types or _in_library(old, friend):
            continue
        yield finding(
            ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED,
            owner,
            f"{owner} no longer befriends {friend}, which no header defines: a "
            "caller that defines it loses access to the private members",
            f"friend {friend}",
            None,
        )
