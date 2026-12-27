# SPDX-License-Identifier: Apache-2.0
"""Extension values for C and C++ records and declarator-owned aggregates."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.declarations import Variable
from ..model.entities import (
    DirectBase,
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    RecordType,
)
from ..model.fact import Fact
from ..model.inline_reach import InlineReach
from .extension_fact_types import ExtensionFact, ReaderSemantics
from .native_record_layout import NATIVE_RECORD_LAYOUT

__all__ = [
    "CXX_DESIGNATOR_ORDERS",
    "CXX_DIRECT_BASES",
    "EMBEDDED_AGGREGATES",
    "DECLARATION_EXTENSION_FIELDS",
    "RECORD_EXTENSION_FIELDS",
    "RECORD_CALL_TRAITS",
    "VARIABLE_EMBEDDED_AGGREGATES",
    "capture_variable_aggregates",
    "decode_embedded_aggregate",
    "capture_declaration_values",
    "capture_record_values",
]


def capture_record_values(
    records: Iterable[RecordType], attribute: str
) -> dict[str, Any]:
    """Omit names shared by multiple record definitions."""
    values: dict[str, Any] = {}
    seen: set[str] = set()
    for record in records:
        key = record.qualified_name or record.name
        if key in seen:
            values.pop(key, None)
        else:
            value = getattr(record, attribute)
            if isinstance(value, Fact):
                value = value.value if value.is_present else None
            if value is not None:
                values[key] = value
        seen.add(key)
    return values


def capture_declaration_values(
    declarations: Any, entities: str, attribute: str
) -> dict[str, Any]:
    """One attribute of ``declarations.types`` or ``declarations.enums`` by name.

    An enum's row is the loss of a fact, so one of two equal names is enough:
    leaving the name out would say that its enumerators were read.
    """
    listed = getattr(declarations, entities)
    if entities != "enums":
        return capture_record_values(listed, attribute)
    return {e.qualified_name or e.name: True for e in listed if getattr(e, attribute)}


def _designator_orders(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(fields, (tuple, list))
        and len(fields) >= 2
        and all(isinstance(field, str) and field for field in fields)
        and len(set(fields)) == len(fields)
        for name, fields in value.items()
    ):
        raise TypeError(
            "expected aggregate names mapped to ordered direct member names"
        )
    return {name: tuple(fields) for name, fields in value.items()}


CXX_DESIGNATOR_ORDERS: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.cxx_designator_orders",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="C++ aggregate member order was not observed",
    owner="ADR-062",
    encode=_designator_orders,
    decode=_designator_orders,
)


def _record_call_traits(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and type(v) is bool for k, v in value.items()
    ):
        raise TypeError("expected record names mapped to call-triviality booleans")
    return value


RECORD_CALL_TRAITS: ExtensionFact[dict[str, bool]] = ExtensionFact(
    name="abicheck.record_call_traits",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="C++ call triviality was not recorded",
    owner="ADR-062",
    encode=_record_call_traits,
    decode=_record_call_traits,
)


def _direct_bases(value: Any) -> dict[str, tuple[DirectBase, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(bases, (tuple, list))
        and all(
            isinstance(row, (tuple, list))
            and len(row) == 3
            and isinstance(row[0], str)
            and row[0]
            and type(row[1]) is bool
            and isinstance(row[2], str)
            for row in bases
        )
        and len({row[0] for row in bases}) == len(bases)
        for name, bases in value.items()
    ):
        raise TypeError("expected record names mapped to ordered direct base rows")
    return {
        name: tuple(DirectBase(*base) for base in bases)
        for name, bases in value.items()
    }


CXX_DIRECT_BASES: ExtensionFact[dict[str, tuple[DirectBase, ...]]] = ExtensionFact(
    name="abicheck.cxx_direct_bases",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="canonical C++ direct bases were not observed",
    owner="ADR-062",
    encode=_direct_bases,
    decode=_direct_bases,
)


def decode_embedded_aggregate(value: Any) -> EmbeddedAggregate:
    if (
        not isinstance(value, (tuple, list))
        or len(value) != 2
        or value[0] not in ("struct", "union")
        or not isinstance(value[1], (tuple, list))
    ):
        raise TypeError("invalid embedded aggregate")
    members = []
    for row in value[1]:
        if (
            not isinstance(row, (tuple, list))
            or len(row) != 3
            or not isinstance(row[0], str)
            or not row[0]
            or not isinstance(row[1], str)
            or not row[1]
            or (row[2] is not None and (type(row[2]) is not int or row[2] < 0))
        ):
            raise TypeError("invalid embedded aggregate member")
        members.append(EmbeddedAggregateMember(*row))
    if not members or len({member.name for member in members}) != len(members):
        raise TypeError("embedded aggregate members must be named and unique")
    return EmbeddedAggregate(value[0], tuple(members))


def _aggregate_map(value: Any) -> dict[str, EmbeddedAggregate]:
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not key for key in value
    ):
        raise TypeError("expected names mapped to embedded aggregates")
    return {key: decode_embedded_aggregate(item) for key, item in value.items()}


def _embedded_aggregates(value: Any) -> dict[str, dict[str, EmbeddedAggregate]]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise TypeError("expected record names mapped to embedded aggregate fields")
    return {key: _aggregate_map(item) for key, item in value.items()}


EMBEDDED_AGGREGATES: ExtensionFact[dict[str, dict[str, EmbeddedAggregate]]] = (
    ExtensionFact(
        name="abicheck.embedded_aggregates",
        section="declarations",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="declarator-owned aggregate members were not recorded",
        owner="ADR-062",
        encode=_embedded_aggregates,
        decode=_embedded_aggregates,
    )
)

ANONYMOUS_AGGREGATES: ExtensionFact[dict[str, dict[str, EmbeddedAggregate]]] = (
    ExtensionFact(
        name="abicheck.anonymous_aggregates",
        section="declarations",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="injected anonymous aggregate groups were not recorded",
        owner="ADR-062",
        encode=_embedded_aggregates,
        decode=_embedded_aggregates,
    )
)

VARIABLE_EMBEDDED_AGGREGATES: ExtensionFact[dict[str, EmbeddedAggregate]] = (
    ExtensionFact(
        name="abicheck.variable_embedded_aggregates",
        section="declarations",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="unnamed aggregate members were not recorded for variables",
        owner="ADR-062",
        encode=_aggregate_map,
        decode=_aggregate_map,
    )
)


def capture_variable_aggregates(
    variables: Iterable[Variable],
) -> dict[str, EmbeddedAggregate]:
    """Omit ambiguous linker names shared by different variables."""
    values: dict[str, EmbeddedAggregate] = {}
    seen: set[str] = set()
    for variable in variables:
        name = variable.mangled
        if name in seen:
            values.pop(name, None)
        elif variable.embedded_aggregate is not None:
            values[name] = variable.embedded_aggregate
        seen.add(name)
    return values


def _instantiated_base_patterns(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(targets, (tuple, list))
        and bool(targets)
        and all(isinstance(target, str) and bool(target) for target in targets)
        for name, targets in value.items()
    ):
        raise TypeError("expected record names mapped to selected base patterns")
    return {name: tuple(sorted(set(targets))) for name, targets in value.items()}


INSTANTIATED_BASE_PATTERNS: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.instantiated_base_patterns",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no selected partial base patterns were recorded",
    owner="ADR-062",
    encode=_instantiated_base_patterns,
    decode=_instantiated_base_patterns,
)

WITNESSED_BASE_MEMBERS: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.witnessed_base_members",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no concrete exported base members were witnessed",
    owner="ADR-062",
    encode=_instantiated_base_patterns,
    decode=_instantiated_base_patterns,
)

CXX_WITNESSED_BASE_MEMBERS: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.cxx_witnessed_base_members",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no concrete base members were witnessed for public class templates",
    owner="ADR-062",
    encode=_instantiated_base_patterns,
    decode=_instantiated_base_patterns,
)


def _encode_inline_reach(value: InlineReach) -> dict[str, object]:
    if not isinstance(value, InlineReach):
        raise TypeError("expected an InlineReach")
    return value.to_json()


#: ADR-049's 2026-12-12 amendment: entities public inline/template bodies
#: reach (``AbiSnapshot.cxx_inline_reach``, ``model/inline_reach.py``).
CXX_INLINE_REACH: ExtensionFact[InlineReach] = ExtensionFact(
    name="abicheck.cxx_inline_reach",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as=(
        "inline-reach evidence was not collected: no export is admitted on "
        "the strength of a public inline or template body"
    ),
    owner="ADR-049",
    encode=_encode_inline_reach,
    decode=InlineReach.from_json,
)


def _friend_template_values(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(owner, str)
        and isinstance(friends, (list, tuple))
        and all(isinstance(friend, str) and friend for friend in friends)
        for owner, friends in value.items()
    ):
        raise TypeError("expected record names mapped to class-template friends")
    return {owner: tuple(sorted(set(friends))) for owner, friends in value.items()}


CXX_FRIEND_TEMPLATES: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.cxx_friend_templates",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="class-template friendship was not established",
    owner="ADR-062",
    encode=_friend_template_values,
    decode=_friend_template_values,
)


def _flagged_names(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str) and flag is True for name, flag in value.items()
    ):
        raise TypeError("expected enum names mapped to true")
    return dict(value)


UNLISTED_ENUMS: ExtensionFact[dict[str, bool]] = ExtensionFact(
    name="abicheck.unlisted_enums",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="every enum's enumerators were read",
    owner="ADR-062",
    encode=_flagged_names,
    decode=_flagged_names,
)

RECORD_EXTENSION_FIELDS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("trivial_for_calls", RECORD_CALL_TRAITS),
    ("native_record_layout", NATIVE_RECORD_LAYOUT),
    ("cxx_designator_order", CXX_DESIGNATOR_ORDERS),
    ("cxx_friend_templates", CXX_FRIEND_TEMPLATES),
    ("cxx_direct_bases_fact", CXX_DIRECT_BASES),
    ("embedded_aggregates", EMBEDDED_AGGREGATES),
    ("anonymous_aggregates", ANONYMOUS_AGGREGATES),
    ("instantiated_base_patterns", INSTANTIATED_BASE_PATTERNS),
    ("witnessed_base_members", WITNESSED_BASE_MEMBERS),
)


def sync_inline_reach(
    snap: Any,
    write: Callable[[ExtensionFact[InlineReach], InlineReach], None],
    drop: Callable[[ExtensionFact[InlineReach]], None],
    *,
    blocked: bool,
) -> None:
    # An observed but empty reach is persisted too.
    if blocked:
        return
    if (reach := getattr(snap, "cxx_inline_reach", None)) is not None:
        write(CXX_INLINE_REACH, reach)
    else:
        drop(CXX_INLINE_REACH)


def apply_inline_reach(snap: Any, fact: Fact[InlineReach], *, blocked: bool) -> None:
    """Restore inline reach; an undecodable stored value is refused."""
    if fact.status is FactStatus.PRESENT:
        snap.cxx_inline_reach = fact.value
    elif fact.status is FactStatus.FAILED and not blocked:
        raise SnapshotError("snapshot's cxx_inline_reach extension fact is unreadable")


#: Every per-declaration fact as (list on ``snap.declarations``, attribute, fact).
#: The list is a name, because reading it decodes a lazily loaded snapshot.
DECLARATION_EXTENSION_FIELDS: tuple[tuple[str, str, ExtensionFact[Any]], ...] = (
    *(("types", *row) for row in RECORD_EXTENSION_FIELDS),
    ("enums", "enumerators_unseen", UNLISTED_ENUMS),
)
