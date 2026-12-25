# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Overrides that take a vtable slot of their own.

Itanium C++ ABI 2.5.2: a class's primary vtable has an entry for every virtual
function the class declares, unless the function overrides one of the *primary*
base. Overriding a virtual of any other base therefore adds a slot, in
declaration order, and moves every later one. Two vtable lists that differ only
by such an override look like a slot whose owner was renamed.

The primary base (2.4) is the first direct non-virtual base that has a vtable
pointer, or, without one, the first virtual base that is nearly empty.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ..diff_cxx_rules import _owner_descends_from, owner_class_of, virtual_signature_key
from ..model import Function, RecordType, resolved_fact_value

__all__ = ["adds_primary_slot", "outside_primary_chain"]


def _dynamic(record: RecordType) -> bool | None:
    """Whether the class has a vtable pointer; ``None`` when not recorded."""
    vptr, vtable = record.vptr_offset_bits_fact, record.vtable_fact
    if resolved_fact_value(vtable, []) or resolved_fact_value(vptr, None) is not None:
        return True
    known = (vptr is not None and vptr.is_present) or (
        vtable is not None and vtable.is_present
    )
    return False if known else None


def _nearly_empty(record: RecordType) -> bool:
    """A vtable pointer and nothing else (Itanium C++ ABI 1.1)."""
    return not record.fields and record.size_bits in (32, 64)


def _primary_chain(owner: str, types: Mapping[str, RecordType]) -> set[str] | None:
    """*owner*'s primary base, that base's own, and so on; ``None`` when a
    class on the way does not record what decides it."""
    chain: set[str] = set()
    current = owner
    while True:
        record = types.get(current)
        if record is None:
            return None
        direct = record.cxx_direct_bases_fact.value or ()
        named = [
            *resolved_fact_value(record.bases_fact, []),
            *resolved_fact_value(record.virtual_bases_fact, []),
        ]
        if len(direct) != len(named):
            return None
        primary: str | None = None
        for virtual in (False, True):
            for base in direct:
                if base.virtual != virtual or primary is not None:
                    continue
                known = types.get(base.identity)
                dynamic = _dynamic(known) if known is not None else None
                if known is None or dynamic is None:
                    return None
                if dynamic and (not virtual or _nearly_empty(known)):
                    primary = base.identity
        if primary is None:
            return chain
        if primary == owner or primary in chain:
            return None
        chain.add(primary)
        current = primary


def outside_primary_chain(
    owner: str, ancestor: str, types: Mapping[str, RecordType]
) -> bool:
    """Whether *ancestor*, a base of *owner*, is known not to be on the chain
    of primary bases whose vtable slots *owner* reuses."""
    chain = _primary_chain(owner, types)
    return chain is not None and ancestor != owner and ancestor not in chain


def adds_primary_slot(
    pairs: Iterable[tuple[str, str]],
    before: Mapping[str, Function],
    after: Mapping[str, Function],
    types: Mapping[str, RecordType],
) -> bool:
    """Whether some slot of *pairs* (entry before, entry after) went to an
    override that is known to need a further slot in its own primary vtable.

    One override can take the slots of several bases; it reuses a slot when
    any of them is on the primary chain. Destructors are left out: a class has
    one, declared or not, so it never starts overriding.
    """
    owners: dict[str, set[str]] = {}
    for old_entry, new_entry in pairs:
        f_old, f_new = before.get(old_entry), after.get(new_entry)
        if old_entry == new_entry or f_old is None or f_new is None:
            continue
        old_owner = owner_class_of(f_old)
        if old_owner and not virtual_signature_key(f_new).startswith("~"):
            owners.setdefault(new_entry, set()).add(old_owner)
    return any(
        (owner := owner_class_of(after[entry])) is not None
        and all(
            _owner_descends_from(owner, base, types)
            and outside_primary_chain(owner, base, types)
            for base in replaced
        )
        for entry, replaced in owners.items()
    )
