# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Whether losing trivial copyability changes how a type is passed.

``std::is_trivially_copyable`` and the C++ ABI's "non-trivial for the purposes
of calls" are different properties. The ABI one looks only at the copy and move
constructors and the destructor (Itanium C++ ABI 3.1.2.3, [class.temporary]/3),
so an added ``operator=`` changes the trait and leaves every call as it was.
The Microsoft ABI differs: a user-provided ``operator=`` also moves a returned
object from a register to memory, so on a PE library the trait proves nothing.
And a type no signature passes or returns by value has no such call at all.

Either way existing binaries keep working. Source that needs the trait
(``std::atomic<T>``, ``std::bit_cast``, a ``static_assert``) does not compile,
so the finding stays, as a source break.
"""

from __future__ import annotations

from ..model import AbiSnapshot, RecordType
from ..model.aggregate_spelling import member_type_spellings
from ..model.execution_cache import memoized_property
from ..model.type_identifiers import IDENT_RE
from .typedef_spelling_keys import typedef_spelling_index, typedef_target

__all__ = ["ValueUses", "passing_is_unchanged"]


def _by_value_names(spelling: str) -> set[str]:
    """The leaf type names *spelling* names other than behind ``*`` or ``&``.

    A name inside template arguments counts: the template may hold or pass it
    by value.
    """
    out: set[str] = set()
    for match in IDENT_RE.finditer(spelling):
        rest = spelling[match.end() :].lstrip()
        while rest.startswith(("const", "volatile")):
            rest = rest.removeprefix("const").removeprefix("volatile").lstrip()
        if not rest.startswith(("*", "&")):
            out.add(match.group(0).rsplit("::", 1)[-1])
    return out


class ValueUses:
    """The type names one snapshot's signatures pass or return by value."""

    def __init__(self, snap: AbiSnapshot) -> None:
        self._snap = snap
        self.is_pe = snap.pe is not None

    @memoized_property
    def names(self) -> frozenset[str]:
        """Leaf names, with every typedef resolved to what it names."""
        decls = self._snap.declarations
        used: set[str] = set()
        for fn in decls.functions:
            for spelling in (fn.return_type, *(p.type for p in fn.params)):
                used |= _by_value_names(spelling or "")
        slots = [t for rec in decls.types for t in member_type_spellings(rec)]
        slots += [v.type for v in decls.variables]
        slots += [*decls.typedefs.values(), *decls.typedefs_qualified.values()]
        for spelling in slots:
            # Storage is not a call; a function type in any slot describes one.
            if "(" in (spelling or ""):
                used |= _by_value_names(spelling)
        index = typedef_spelling_index(self._snap)
        queue, seen = list(used), set(used)
        while queue:
            for key in index.keys_for(queue.pop()):
                named = _by_value_names(typedef_target(self._snap, key)) - seen
                seen |= named
                queue.extend(named)
        return frozenset(seen)


def passing_is_unchanged(
    old: RecordType, new: RecordType, old_uses: ValueUses, new_uses: ValueUses
) -> str | None:
    """Why no call passes the type differently, or ``None`` when one may."""
    if (
        not (old_uses.is_pe or new_uses.is_pe)
        and old.trivial_for_calls is not None
        and old.trivial_for_calls == new.trivial_for_calls
    ):
        return (
            "Its copy and move constructors and destructor still allow the "
            "same calling convention, so existing binaries are unaffected."
        )
    leaf = old.name.rsplit("::", 1)[-1].split("<", 1)[0]
    if leaf not in old_uses.names and leaf not in new_uses.names:
        return (
            "No declared function passes or returns it by value, so existing "
            "binaries are unaffected."
        )
    return None
