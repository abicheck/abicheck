# SPDX-License-Identifier: Apache-2.0
"""Pair the constants of unnamed enums with what declares them on the other side.

``enum { MAX = 16 };`` gives source one name, ``MAX``. Naming the enum keeps
that name and its value, so a constant is paired with the enum that still
declares it instead of reading as removed. A constant that is no enumerator any
more is a changed form, which ``compare/constant_forms`` alone answers for.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..model.entities import EnumMember, EnumType
from ..model.execution_cache import memoized
from ..model.identity import entity_id_for_enum
from ..model.snapshot import AbiSnapshot
from ..model.unnamed_enums import (
    ENUMERATOR_PREFIX,
    comparable_enum_declarations,
    is_unnamed_enumerator,
)


def comparable_enums(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[list[EnumType], list[EnumType]]:
    """Both sides' enums, each unnamed constant beside its counterpart."""
    before, after = map(list, comparable_enum_declarations(old, new))
    if old.language_profile == new.language_profile == "c":
        # C has no scope inside a record: every enumerator is a file-scope name.
        before, after = _unscoped(before), _unscoped(after)
    if not (old.from_headers and new.from_headers):
        # Debug information lists the enums its unit uses, so one that is
        # missing there says nothing.
        return _shared(before, after), _shared(after, before)
    return (
        before + _declared_elsewhere(before, after, old),
        after + _declared_elsewhere(after, before, new),
    )


def _key(enum: EnumType) -> str:
    return enum.qualified_name or enum.name


def _unscoped(enums: list[EnumType]) -> list[EnumType]:
    return [
        replace(
            e,
            qualified_name=None,
            qualified_name_fact=None,
            entity_id=entity_id_for_enum((), e.name),
        )
        if is_unnamed_enumerator(e)
        else e
        for e in enums
    ]


def _shared(side: list[EnumType], other: Iterable[EnumType]) -> list[EnumType]:
    keys = {_key(e) for e in other}
    return [e for e in side if not is_unnamed_enumerator(e) or _key(e) in keys]


def _declared_elsewhere(
    side: list[EnumType], other: list[EnumType], snapshot: AbiSnapshot
) -> list[EnumType]:
    """The unnamed constants of *other* that a named enum of *side* declares."""
    keys = {_key(e) for e in side}
    wanted = [e for e in other if is_unnamed_enumerator(e) and _key(e) not in keys]
    if not wanted:
        return []
    in_c = snapshot.language_profile == "c"
    named: dict[tuple[str, str], tuple[int, EnumType]] = {}
    for enum in side:
        if is_unnamed_enumerator(enum) or enum.is_scoped:
            continue
        scope = "" if in_c else _scope(enum)
        for member in enum.members:
            named[scope, member.name] = member.value, enum
    found = []
    for enum in wanted:
        constant, scope = enum.members[0].name, _scope(enum)
        declared = named.get((scope, constant))
        if declared is None:
            continue
        value, owner = declared
        width = "?" if enum.underlying_type == "?" else owner.underlying_type
        found.append(
            replace(enum, members=[EnumMember(constant, value)], underlying_type=width)
        )
    return found


def _scope(enum: EnumType) -> str:
    return _key(enum).rpartition("::")[0]


@memoized(maxsize=4096)
def record_owner(enum_name: str) -> str | None:
    """The record whose member has the unnamed enum *enum_name* as its type.

    Debug information names no other declaration that leads to the constant.
    """
    scope, found, _ = enum_name.rpartition("::" + ENUMERATOR_PREFIX)
    return scope if found else None
