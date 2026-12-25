# SPDX-License-Identifier: Apache-2.0
"""Report a class a client can no longer initialize member by member.

``Span s = {2, 7};`` initializes the members of a class that has no
constructor of its own ([dcl.init.aggr]). Any constructor the class provides
ends that, a default constructor too, and then the braces need a constructor
taking those values: one parameter per member, of the member's type and in the
member's place. A union takes its first member, and from C++17 on a class takes
its public base classes before its members. The binary does not change: the old
client stored the members itself.

Only constructors that must be user-provided count: one with ordinary
parameters, or one that is not inline. An inline default constructor may be
``= default``, which leaves a C++11 to C++17 class an aggregate, and neither
header backend records which it is; that case is not reported. A class that
also lost its implicit default constructor is reported by that loss.

Three more cases are not reported. A constructor template may take the values.
A base class the headers do not define may have a virtual function, and then
the class never was an aggregate. A constructor whose parameters have the types
of the members but unrelated names is taken to set them in order.

The other way, Clang does not evaluate a ``nullptr`` default argument, so a
constructor with one is reported there though ``= {...}`` still means the same.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import canonicalize_type_name
from ..model.change_catalog.kinds import ChangeKind
from ..model.language_standard import language_standard_year
from ..model.source_contract_evidence import public_reachability
from ..model.vocabulary import AccessLevel, ScopeOrigin
from .constructor_replacement import constructed_class, copies_or_moves
from .member_types import INTEGER_BITS

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function, RecordType
    from ..model.change import Change
    from ..model.declarations import Param
    from ..model.entities import TypeField

__all__ = ["lost_aggregate_initialization", "stands_alone"]

#: Zero as a default argument, lower case: CastXML writes ``0.``, Clang ``False``.
_ZEROS = frozenset(("0 0. 0.0 0.f 0.0f 0u 0l 0ul false nullptr null '\\0'").split())
_LIST = re.compile(r"\binitializer_list<(?P<type>.*)>")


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


@dataclass(frozen=True)
class _Element:
    """One value of ``= {...}``: a member, or a base class without a name."""

    name: str
    type: str
    identities: tuple[str, ...] | None = None
    default: str | None = None


def _identities(value: Param | TypeField) -> tuple[str, ...] | None:
    fact = value.type_identities_fact
    return tuple(fact.value or ()) if fact is not None and fact.is_present else None


def _bases(record: RecordType, records: Mapping[str, RecordType]) -> list[str] | None:
    """The bases of *record*, or ``None`` unless each is public, not virtual,
    and known to have no virtual function anywhere."""
    if not _never_dynamic(record, records) or record.bases_fact is None:
        return None
    names = list(record.bases_fact.value or ())
    if not names:
        return names
    known = record.base_access_fact
    access = (known.value if known.is_present else None) or {}
    return names if all(access.get(name) == "public" for name in names) else None


def _never_dynamic(record: RecordType, records: Mapping[str, RecordType]) -> bool:
    """Whether *record* is known to have no virtual function or base."""
    if stands_alone(record):
        return True
    facts = (record.virtual_bases_fact, record.vtable_fact)
    if any(f is None or not f.is_present or f.value for f in facts):
        return False
    bases = record.bases_fact
    return bases is not None and all(
        (base := records.get(name.rpartition("::")[2])) is not None
        and _never_dynamic(base, records)
        for name in bases.value or ()
    )


def _elements(record: RecordType, records: Mapping[str, RecordType]) -> list[_Element]:
    """The values ``= {...}`` gives *record*; none when anything but its
    constructors keeps it from being an aggregate."""
    if record.is_opaque or any(
        field.access is not AccessLevel.PUBLIC for field in record.fields
    ):
        return []
    bases = _bases(record, records)
    if bases is None:
        return []
    members = [
        _Element(f.name, f.type, _identities(f), f.default) for f in record.fields
    ]
    if record.is_union:
        return members[:1]
    return [_Element("", base) for base in bases] + members


def _user_provided(function: Function, owner: str) -> bool:
    if function.is_deleted:
        return False
    return not function.is_inline or bool(
        function.params and not copies_or_moves(function, owner)
    )


def _plain(spelling: str) -> tuple[str, bool]:
    """A type without references and qualifiers, and whether it is a pointer to
    something ``const``."""
    spelling = canonicalize_type_name(spelling.replace("&", " ")).replace("*", " * ")
    pointee, star, _ = spelling.rpartition("*")
    kept = [w for w in spelling.split() if w not in ("const", "volatile")]
    return "".join(kept) if star else " ".join(kept), "const" in pointee.split()


def _binds_any_value(spelling: str) -> bool:
    """Whether a parameter is no reference, or one to ``const``: ``T &`` rejects
    the value ``2`` and ``T &&`` rejects a variable."""
    referent, reference, _ = spelling.rpartition("&")
    top = referent.rpartition("*")[2]
    return not reference or ("const" in top.split() and "&" not in referent)


def _takes(spelling: str, given: tuple[str, ...] | None, value: _Element) -> bool:
    """Whether a parameter of type *spelling* takes *value* unchanged, as list
    initialization asks: no narrowing, and no conversion a header may hide."""
    if not _binds_any_value(spelling):
        return False
    (wanted, const), (held, held_const) = _plain(spelling), _plain(value.type)
    if not value.name:  # a base class, by its leaf name on one of the backends
        return wanted.rpartition("::")[2] == held.rpartition("::")[2]
    if wanted == held:
        return (const or not held_const) and (
            not given or not value.identities or given == value.identities
        )
    wide, narrow = INTEGER_BITS.get(wanted, 0), INTEGER_BITS.get(held, 0)
    signed = not wanted.startswith("u") or held.startswith("u")
    return bool(narrow) and wide > narrow and signed


def _defaults_like(param: Param, member: _Element) -> bool:
    """Whether leaving *member* out still gives it zero, or its initializer."""
    default = (param.default or "").strip()
    return (
        default == (member.default or "").strip()
        or default.endswith(("{}", "()"))
        or (member.default is None and default.lower() in _ZEROS)
    )


def _accepts(function: Function, elements: Sequence[_Element], count: int) -> bool:
    """Whether ``= {...}`` with the first *count* values of *elements* selects
    *function* and means the same.

    A parameter named as another member holds that member's value instead."""
    values = elements[:count]
    if (
        function.is_explicit is True
        or function.access is not AccessLevel.PUBLIC
        or function.is_deleted
    ):
        return False
    params = function.params
    if values and params and (listed := _LIST.search(params[0].type)):
        return all(p.default is not None for p in params[1:]) and all(
            _takes(listed["type"], None, value) for value in values
        )
    names = {element.name.strip("_") for element in elements if element.name}
    if sum(p.default is None for p in params) > len(values):
        return False
    if len(values) > len(params) and function.is_variadic is not True:
        return False
    if values and not all(map(_defaults_like, params[count:], elements[count:])):
        return False
    return all(
        _takes(param.type, _identities(param), value)
        and (
            param.name.strip("_") == value.name.strip("_")
            or param.name.strip("_") not in names
        )
        for param, value in zip(params, values, strict=False)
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
    leaves = _by_leaf(old.declarations.types)
    since_cxx17 = _bases_are_elements(old, new)
    for owner, record in sorted(_public_records(old.declarations.types).items()):
        constructors = added.get(owner, [])
        if not constructors:
            continue
        elements = _elements(record, leaves)
        if (
            owner in declared
            or owner not in current
            or not elements
            or not (since_cxx17 or elements[0].name)
            or not any(_user_provided(f, owner) for f in constructors)
            or not any(_accepts(f, elements, 0) for f in constructors)
            or _has_constructor_template(new, owner)
        ):
            continue
        sizes = range(1, len(elements) + 1)
        if all(any(_accepts(f, elements, n) for f in constructors) for n in sizes):
            continue
        members = ", ".join(f"{e.type} {e.name}".strip() for e in elements)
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


def _by_leaf(records: Iterable[RecordType]) -> dict[str, RecordType]:
    """*records* by unqualified name, without the names two of them share."""
    found: dict[str, RecordType | None] = {}
    for record in records:
        leaf = (record.qualified_name or record.name).rpartition("::")[2]
        found[leaf] = None if leaf in found else record
    return {leaf: record for leaf, record in found.items() if record is not None}


def _bases_are_elements(*sides: AbiSnapshot) -> bool:
    """Whether a client may be C++17, where a class with a base class can be an
    aggregate; only a recorded older standard on both sides says it is not."""
    years = [
        language_standard_year((side.ast_toolchain or {}).get("language_standard"))
        for side in sides
    ]
    return any(year is None or year >= 2017 for year in years)
