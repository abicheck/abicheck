# SPDX-License-Identifier: Apache-2.0
"""Who a change of language linkage (``extern "C"`` or C++) stops.

The header decides which symbol a new C++ caller asks for, the library decides
which one it finds. A program already built needs the old symbol; a program
built now needs the new one. Each is asked of the export table of its side.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fact import replace_with_fact_sync
from .export_names import default_export_names

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.declarations import Function
    from ..model.snapshot import AbiSnapshot

__all__ = ["declared_linkage_changes", "grade_linkage_changes"]


def declared_linkage_changes(
    mangled: str, f_old: Function, f_new: Function
) -> list[Change]:
    """The change of linkage in the headers of a library that kept the C name.

    Both records carry the C name, since the library exports no other, so their
    ``is_extern_c`` agree. Each side must have been read as C++.
    """
    was, now = f_old.declared_extern_c, f_new.declared_extern_c
    if was is None or now is None or was is now:
        return []
    names = {True: 'extern "C"', False: "C++"}
    return [
        make_change(
            ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED,
            symbol=mangled,
            name=f_old.name,
            old=names[was],
            new=names[now],
            entity_id=f_old.entity_id or f_new.entity_id,
        )
    ]


def _verdict(
    f_old: Function, f_new: Function, snapshots: tuple[AbiSnapshot, AbiSnapshot]
) -> Verdict | None:
    """The verdict the export tables support, or ``None`` for the default one.

    The tables are asked for the symbol a caller references. A declaration's own
    export fact also holds for a C++ one bound to the library's C name.
    """
    old_exports, new_exports = map(default_export_names, snapshots)
    if old_exports is None or new_exports is None:
        return None
    links = f_new.is_inline or (
        f_new.mangled in new_exports and f_new.declared_extern_c is not False
    )
    if f_old.declared_extern_c is False or f_old.mangled not in old_exports:
        return Verdict.COMPATIBLE if links else None
    if f_old.mangled not in new_exports:
        return None
    return Verdict.COMPATIBLE if links else Verdict.API_BREAK


def grade_linkage_changes(
    changes: list[Change],
    f_old: Function,
    f_new: Function,
    snapshots: tuple[AbiSnapshot, AbiSnapshot],
) -> list[Change]:
    """Grade a change of linkage by the symbols the libraries export.

    The default is BREAKING: the old symbol is gone. While the new library
    still exports it, programs already built keep working, and only new ones
    can fail to link. Where no program could link before, the change breaks
    none. The same export lost under the new name is the same event.
    """
    kinds = {ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED}
    if not any(c.kind in kinds for c in changes):
        return changes
    if (verdict := _verdict(f_old, f_new, snapshots)) is None:
        return changes
    kinds.add(ChangeKind.FUNC_VISIBILITY_CHANGED)
    reason, rule = {
        Verdict.API_BREAK: ("old_symbol_still_exported", "old_symbol_kept"),
        Verdict.COMPATIBLE: ("new_symbol_exported", "every_caller_links"),
    }[verdict]
    return [
        replace_with_fact_sync(
            change,
            effective_verdict=verdict,
            modulation_reason=reason,
            modulation_rule=f"func_language_linkage_changed.{rule}",
        )
        if change.kind in kinds
        else change
        for change in changes
    ]
