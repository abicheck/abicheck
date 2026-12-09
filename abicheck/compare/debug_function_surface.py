# SPDX-License-Identifier: Apache-2.0
"""Determine whether a binary function inventory has type evidence."""

from ..model import AbiSnapshot
from ..model.debug_evidence import debug_info_evidence
from ..model.surface_facts import is_export_table_only_record


def is_stripped_symbols_only(snap: AbiSnapshot) -> bool:
    """True when *snap* is a stripped, symbols-only dump: it exports symbols but
    carries no type-level evidence (no records/enums/typedefs, no DWARF content)
    and was flagged ``elf_only_mode`` by the dumper.

    Used to gate *parameter* comparison (RD2-5; Codex reviews on PR #275). The
    bare ``"?"`` sentinel is **not** a reliable per-function signal — castxml and
    dwarf_snapshot also emit ``"?"`` for an individually unresolved return/param
    while resolving the rest — so an empty parameter list only means "unknown
    params" when the whole snapshot is a symbols-only stub. In a real
    DWARF/header snapshot an empty list means "takes no arguments", and changes
    like ``f(void)`` → ``f(int)`` must still be diffed.
    """
    if not getattr(snap, "elf_only_mode", False):
        return False
    if snap.declarations.types or snap.declarations.enums or snap.declarations.typedefs:
        return False
    debug = snap.declarations.debug_layout
    signatures = debug.function_signatures if debug is not None else None
    if debug_info_evidence(snap).layout_content or (
        signatures
        and any(
            fn.mangled in signatures and not is_export_table_only_record(fn)
            for fn in snap.declarations.functions
        )
    ):
        return False
    return bool(snap.declarations.functions or snap.declarations.variables)
