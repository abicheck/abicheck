# SPDX-License-Identifier: Apache-2.0
"""A signature change published as a new default version of the same symbol.

With symbol versioning a library can change a function and keep the old one:
``f@V1`` stays for built callers, and ``f@@V2`` serves new links. A header
declares one ``f``, the default, so the two headers show a changed signature.
No built caller is affected: it asked for ``f@V1`` and still gets it. A caller
that is compiled again gets the new signature, so the finding is a source
break.

This holds only when the new library defines the old default version as a
*different function* from the new default. Two versions of one address are one
function, which has the new signature. The export table records no address, so
the two entries must differ in size, address alignment or code. Entries that
cannot be told apart keep the finding's own grade, as does an old library
that gave the symbol no version.
"""

from __future__ import annotations

from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.elf_facts import ElfMetadata, ElfSymbol
from .edge_query import export_table_covered

__all__ = ["grade_retained_versions"]

#: What a caller compiled against one signature gets wrong about another.
_SIGNATURE_KINDS = frozenset(
    {
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.FUNC_VARIADIC_ADDED,
        ChangeKind.FUNC_VARIADIC_REMOVED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
        ChangeKind.CALLING_CONVENTION_CHANGED,
    }
)


def _default(elf: ElfMetadata, name: str) -> ElfSymbol | None:
    """The one versioned definition a link against *elf* binds *name* to."""
    found = [
        symbol
        for symbol in elf.symbol_aliases.get(name, ())
        if symbol.is_default and symbol.version in elf.versions_defined
    ]
    return found[0] if len(found) == 1 else None


def _distinct(left: ElfSymbol, right: ElfSymbol) -> bool:
    """Whether two entries of one table are provably two functions."""
    return any(
        a and b and a != b
        for a, b in (
            (left.size, right.size),
            (left.value_alignment, right.value_alignment),
            (left.code_hash, right.code_hash),
        )
    )


def _keeps_old_default(old: ElfMetadata, new: ElfMetadata, name: str) -> bool:
    before, after = _default(old, name), _default(new, name)
    if before is None or after is None or before.version == after.version:
        return False
    kept = [s for s in new.symbol_aliases[name] if s.version == before.version]
    return len(kept) == 1 and _distinct(kept[0], after)


def grade_retained_versions(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the signature findings whose old function stays under its version.

    Mutates the matching changes in place and returns the same list.
    """
    candidates = [
        change
        for change in changes
        if change.kind in _SIGNATURE_KINDS and change.effective_verdict is None
    ]
    if (
        not candidates
        or old.elf is None
        or new.elf is None
        or not export_table_covered(old, "elf")
        or not export_table_covered(new, "elf")
    ):
        return changes
    for change in candidates:
        if _keeps_old_default(old.elf, new.elf, change.symbol):
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "signature.old_version_kept"
            change.modulation_reason = (
                "the new library keeps the old function under the symbol version "
                "that built callers ask for"
            )
    return changes
