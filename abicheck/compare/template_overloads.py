# SPDX-License-Identifier: Apache-2.0
"""Compare what a function template declares beside its types.

A template has no symbol, so its attributes and the overloads its default
arguments collide with are read from ``AbiSnapshot.cxx_source_names``. A side
without the row for a template proves nothing about it, and nothing is reported.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from .diagnostic_attributes import grade_lost_attributes
from .template_heads import function_heads

if TYPE_CHECKING:
    from ..model.change import Change

#: ``(return type, parameters, qualifiers)``; a defaulted parameter ends in ``=``.
_Signature = tuple[str, tuple[str, ...], str]


def _finding(kind: ChangeKind, name: str, detail: str, **kwargs: Any) -> Change:
    return make_change(
        kind,
        symbol=name,
        name=name,
        detail=detail,
        description=detail,
        qualified_name=name,
        **kwargs,
    )


def _defaulted(parameter: str) -> bool:
    return keys.parameter_marks(parameter)[2]


def _types(parameters: tuple[str, ...]) -> list[tuple[str, bool]]:
    return [keys.parameter_marks(p)[:2] for p in parameters]


def _key(signature: _Signature) -> str:
    """The signature's name in the rows that describe an overload."""
    _, parameters, qualifiers = signature
    written = ", ".join(t + "..." * pack for t, pack in _types(parameters))
    return f"({written}){' ' + qualifiers if qualifiers else ''}"


def _signatures(value: str) -> list[_Signature]:
    return [(str(r), tuple(map(str, p)), str(q)) for r, p, q in json.loads(value)]


def _attributes(value: str) -> set[str]:
    return set(filter(None, value.split(",")))


def _call_counts(signature: _Signature) -> range:
    required = len(signature[1])
    while required and _defaulted(signature[1][required - 1]):
        required -= 1
    return range(required, len(signature[1]) + 1)


def _same_call(a: _Signature, b: _Signature, count: int) -> bool:
    """Whether a call with *count* arguments deduces and binds both alike."""
    return (
        a[2] == b[2]
        and count in _call_counts(a)
        and count in _call_counts(b)
        and _types(a[1][:count]) == _types(b[1][:count])
    )


def _unconstrained(signature: _Signature, row: str | None) -> bool:
    """Whether nothing but the call's arguments can rule the template out.

    A constraint, a defaulted template parameter, a dependent default parameter
    and a computed return type can each remove it from the overload set.
    """
    heads = function_heads(row).get(_key(signature), [])
    if not heads or any(
        "constrained" in head.flags or any(map(_defaulted, head.parameters))
        for head in heads
    ):
        return False
    spelled = (signature[0], *filter(_defaulted, signature[1]))
    return not any("type-param" in s and ("<" in s or "::" in s) for s in spelled)


def _collisions(
    name: str, before: str, after: str, head: str | None
) -> Iterator[Change]:
    old_set, new_set = _signatures(before), _signatures(after)
    kept = [s for s in old_set if s in new_set]
    for added in (s for s in new_set if s not in old_set):
        for old in kept:
            if old[0] != added[0] or not (
                _unconstrained(old, head) and _unconstrained(added, head)
            ):
                continue
            counts = [
                n
                for n in _call_counts(old)
                if _same_call(old, added, n)
                and not any(_same_call(old, s, n) for s in old_set if s != old)
            ]
            if not counts:
                continue
            yield _finding(
                ChangeKind.OVERLOAD_AMBIGUITY_INTRODUCED,
                name,
                f"A call of template {name} with {counts[-1]} argument(s) now "
                f"matches both {name}{_key(old)} and {name}{_key(added)}",
                old=name + _key(old),
                new=name + _key(added),
                effective_verdict=Verdict.API_BREAK,
                modulation_rule="overload_ambiguity.default_arguments",
                modulation_reason="Every call with these arguments matches both "
                "overloads: one of them has defaults for the rest.",
            )
            break


def template_overload_changes(
    old: Mapping[str, str], new: Mapping[str, str]
) -> Iterator[Change]:
    """Attributes and new ambiguities of the templates both tables declare."""
    before = keys.family_rows(old, keys.TEMPLATE_ATTRIBUTES)
    after = keys.family_rows(new, keys.TEMPLATE_ATTRIBUTES)
    for head in sorted(before.keys() & after.keys()):
        had, has = _attributes(before[head]), _attributes(after[head])
        if gained := ", ".join(sorted(has - had)):
            yield _finding(
                ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED,
                head,
                f"Template {head} gained contract attribute(s): {gained}",
                new=gained,
            )
        if lost := ", ".join(sorted(had - has)):
            yield grade_lost_attributes(
                _finding(
                    ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED,
                    head,
                    f"Template {head} lost contract attribute(s): {lost}",
                    old=lost,
                ),
                had - has,
            )
    functions = keys.family_rows(new, keys.TEMPLATE_FUNCTION)
    for name, value in sorted(keys.family_rows(old, keys.TEMPLATE_FUNCTION).items()):
        if functions.get(name, value) != value:
            yield from _collisions(
                name, value, functions[name], new.get(keys.TEMPLATE_HEAD + name)
            )
