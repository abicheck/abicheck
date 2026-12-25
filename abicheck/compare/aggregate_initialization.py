# SPDX-License-Identifier: Apache-2.0
"""Report a class a client can no longer initialize member by member.

``Span s = {2, 7};`` initializes the members of a class that has no
constructor of its own ([dcl.init.aggr]). Any constructor the class provides
ends that, a default constructor too, and then the braces need a constructor
taking that many arguments. The binary does not change: the old client stored
the members itself.

Only constructors that must be user-provided count: one with ordinary
parameters, or one that is not inline. An inline default constructor may be
``= default``, which leaves a C++11 to C++17 class an aggregate, and neither
header backend records which it is; that case is not reported. A class that
also lost its implicit default constructor is reported by that loss.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability
from ..model.vocabulary import AccessLevel, ScopeOrigin
from .constructor_replacement import constructed_class, copies_or_moves

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function, RecordType
    from ..model.change import Change

__all__ = ["lost_aggregate_initialization", "stands_alone"]


def _declared_constructors(side: AbiSnapshot) -> dict[str, list[Function]]:
    found: dict[str, list[Function]] = {}
    for function in side.declarations.functions:
        if function.is_compiler_generated is True:
            continue
        if (owner := constructed_class(function)) is not None:
            found.setdefault(owner, []).append(function)
    return found


def stands_alone(record: RecordType) -> bool:
    """Whether *record* is known to have no base class and no virtual function."""
    facts = (record.bases_fact, record.virtual_bases_fact, record.vtable_fact)
    return all(f is not None and f.is_present and not f.value for f in facts)


def _public_members_only(record: RecordType) -> bool:
    """Whether *record* is an aggregate as far as anything but its
    constructors decides."""
    return (
        not record.is_union
        and not record.is_opaque
        and stands_alone(record)
        and bool(record.fields)
        and all(field.access is AccessLevel.PUBLIC for field in record.fields)
    )


def _user_provided(function: Function, owner: str) -> bool:
    if function.is_deleted:
        return False
    return not function.is_inline or bool(
        function.params and not copies_or_moves(function, owner)
    )


def _accepts(function: Function, count: int) -> bool:
    """Whether ``= {...}`` with *count* values may select *function*; a list
    constructor takes any number."""
    if any("initializer_list<" in p.type for p in function.params):
        return True
    required = sum(p.default is None for p in function.params)
    return (
        function.is_explicit is not True
        and function.access is AccessLevel.PUBLIC
        and not function.is_deleted
        and required <= count
        and (count <= len(function.params) or function.is_variadic is True)
    )


def _has_constructor_template(side: AbiSnapshot, owner: str) -> bool:
    """A constructor template takes whatever its parameters deduce."""
    name = f"function {owner}::{owner.rpartition('::')[2]}"
    return any(
        key.partition("(")[0] == name for key in side.cxx_template_defaults or ()
    )


def lost_aggregate_initialization(
    old: AbiSnapshot, new: AbiSnapshot
) -> Iterator[Change]:
    if not (old.from_headers and new.from_headers):
        return
    added = _declared_constructors(new)
    if not added:
        return
    declared = _declared_constructors(old)
    current = _public_records(new.declarations.types)
    for owner, record in sorted(_public_records(old.declarations.types).items()):
        constructors = added.get(owner, [])
        if (
            owner in declared
            or owner not in current
            or not _public_members_only(record)
            or not any(_user_provided(f, owner) for f in constructors)
            or not any(_accepts(f, 0) for f in constructors)
            or _has_constructor_template(new, owner)
        ):
            continue
        sizes = range(1, len(record.fields) + 1)
        if all(any(_accepts(f, n) for f in constructors) for n in sizes):
            continue
        members = ", ".join(f"{f.type} {f.name}" for f in record.fields)
        yield make_change(
            ChangeKind.INLINE_FUNCTION_REMOVED,
            symbol=f"{owner}::{{{members}}}",
            name=f"{owner}{{{members}}}",
            description=(
                f"{owner} has a constructor now and no longer offers aggregate "
                f"initialization from {{{members}}}"
            ),
            old_value=f"{{{members}}}",
            new_value=None,
            entity_id=record.entity_id,
            **public_reachability(True),
        )


def _public_records(records: Iterable[RecordType]) -> dict[str, RecordType]:
    return {
        r.qualified_name or r.name: r
        for r in records
        if r.origin is ScopeOrigin.PUBLIC_HEADER
    }
