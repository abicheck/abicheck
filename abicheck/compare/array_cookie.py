# SPDX-License-Identifier: Apache-2.0
"""Whether ``new T[n]`` stores an element count before the array.

Itanium C++ ABI 2.7: an array allocation carries a cookie unless ``T`` has a
trivial destructor and its usual array deallocation function takes one
argument. The compiler of the ``new`` expression and that of the ``delete``
expression both build the rule in, so when a class member
``operator delete[](void *)`` starts or stops taking a size, an array one side
allocates is freed by the other at an address off by the cookie.

A destructor that becomes non-trivial also adds the cookie, but it makes the
class non-trivially-copyable, which ``TRIVIALLY_COPYABLE_LOST`` reports; this
module needs the trait to hold on both sides, so that a cookie can come from
the deallocation function alone.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..diff_cxx_rules import owner_class_of
from ..diff_helpers import make_change
from ..model import FactStatus
from ..model.change_catalog.kinds import ChangeKind

if TYPE_CHECKING:
    from ..model import AbiSnapshot, RecordType
    from ..model.change import Change

#: ``operator delete[](void *)`` and its sized form. An aligned or destroying
#: form matches neither, and leaves the class undecided.
_DELETE_ARRAY = re.compile(r"_ZN.+daE(?P<parameters>.+)")
_PLAIN, _SIZED = frozenset({"Pv"}), frozenset({"Pvm", "Pvj", "Pvy"})


def _deallocators(snapshot: AbiSnapshot) -> dict[str, set[str]]:
    """``{class: parameter manglings}`` of the member ``operator delete[]``s."""
    found: dict[str, set[str]] = {}
    for function in snapshot.declarations.functions:
        match = _DELETE_ARRAY.fullmatch(function.mangled)
        if match and (owner := owner_class_of(function)) is not None:
            found.setdefault(owner, set()).add(match["parameters"])
    return found


def _records(snapshot: AbiSnapshot) -> dict[str, RecordType]:
    return {t.qualified_name or t.name: t for t in snapshot.declarations.types}


def _has_no_base(record: RecordType) -> bool:
    facts = (record.bases_fact, record.virtual_bases_fact)
    return all(
        f is not None and f.status is FactStatus.PRESENT and not f.value for f in facts
    )


def _counts_elements(declared: set[str]) -> bool | None:
    """Whether the class's own functions call for a cookie; ``None``: undecided.

    With both forms declared, compilers disagree on which one is the usual
    function, so that class is undecided too.
    """
    if declared <= _PLAIN:
        return False
    return True if declared <= _SIZED else None


@registry.detector("array_cookie")
def diff_array_cookie(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = _deallocators(old), _deallocators(new)
    owners = {o for o in before.keys() | after.keys() if before.get(o) != after.get(o)}
    if not owners:
        return []
    changes: list[Change] = []
    old_records, new_records = _records(old), _records(new)
    for owner in sorted(owners & old_records.keys() & new_records.keys()):
        records = (old_records[owner], new_records[owner])
        if not all(r.is_trivially_copyable is True for r in records):
            continue
        declared_twice = owner in before and owner in after
        if not declared_twice and not all(_has_no_base(r) for r in records):
            # A side without its own function may inherit one.
            continue
        was, now = (
            _counts_elements(side.get(owner, set())) for side in (before, after)
        )
        if was is None or now is None or was is now:
            continue
        changes.append(
            make_change(
                ChangeKind.ARRAY_COOKIE_CHANGED,
                symbol=owner,
                name=owner,
                old="element count stored" if was else "no element count",
                new="element count stored" if now else "no element count",
            )
        )
    return changes
