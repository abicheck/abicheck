# SPDX-License-Identifier: Apache-2.0
"""Compare only specialization pairs with independent compiler observations."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind as K

_Row = dict[str, str]
_Table = dict[str, _Row]

_DIRECT = {
    "record": {
        "size": K.TYPE_SIZE_CHANGED,
        "align": K.TYPE_ALIGNMENT_CHANGED,
        "bases": K.TYPE_BASE_CHANGED,
        "virtuals": K.TYPE_VTABLE_CHANGED,
        "kind": K.TYPE_KIND_CHANGED,
    },
    "field": {
        "type": K.TYPE_FIELD_TYPE_CHANGED,
        "bits": K.FIELD_BITFIELD_CHANGED,
        "offset": K.TYPE_FIELD_OFFSET_CHANGED,
    },
    "method": {
        "result": K.CONSTEXPR_VALUE_CHANGED,
        "returns": K.FUNC_RETURN_CHANGED,
        "params": K.FUNC_PARAMS_CHANGED,
        "const": K.FUNC_CV_CHANGED,
        "volatile": K.FUNC_CV_CHANGED,
        "ref": K.FUNC_REF_QUAL_CHANGED,
        "static": K.FUNC_STATIC_CHANGED,
        "convention": K.CALLING_CONVENTION_CHANGED,
        "condition": K.CTOR_EXPLICIT_CONDITION_CHANGED,
        "requires": K.CONCEPT_CONSTRAINT_CHANGED,
    },
    "alias": {"type": K.TYPEDEF_BASE_CHANGED},
    "enum": {"size": K.ENUM_UNDERLYING_SIZE_CHANGED},
    "nested": {
        "defaults": K.TEMPLATE_PARAM_DEFAULT_CHANGED,
        "constraints": K.CONCEPT_CONSTRAINT_CHANGED,
    },
}
_DIRECT["function"] = _DIRECT["method"]
for _key in ("static", "variable"):
    _DIRECT[_key] = {
        "type": K.VAR_TYPE_CHANGED,
        "align": K.VAR_ALIGNMENT_CHANGED,
        "value": K.CONSTANT_CHANGED,
        "pattern": K.VARIABLE_TEMPLATE_PATTERN_CHANGED,
    }

# First entry is the transition to true, second the transition to false.
_FLAGS: dict[str, tuple[K | None, K | None]] = {
    "abstract": (K.TYPE_BECAME_ABSTRACT, K.TYPE_LOST_ABSTRACT),
    "trivially_copyable": (None, K.TRIVIALLY_COPYABLE_LOST),
    "virtual": (K.FUNC_VIRTUAL_ADDED, K.FUNC_VIRTUAL_REMOVED),
    "pure_virtual": (K.FUNC_VIRTUAL_BECAME_PURE, None),
    "constexpr": (None, K.FUNC_CONSTEXPR_REMOVED),
    "consteval": (K.FUNC_CONSTEVAL_ADDED, None),
    "noexcept": (K.FUNC_NOEXCEPT_ADDED, K.FUNC_NOEXCEPT_REMOVED),
    "deleted": (K.FUNC_DELETED, None),
    "inline": (K.FUNC_BECAME_INLINE, K.FUNC_LOST_INLINE),
    "explicit": (K.CTOR_EXPLICIT_ADDED, K.CTOR_EXPLICIT_REMOVED),
    "variadic": (K.FUNC_VARIADIC_ADDED, K.FUNC_VARIADIC_REMOVED),
    "mutable": (K.FIELD_BECAME_MUTABLE, K.FIELD_LOST_MUTABLE),
    "override": (K.FUNC_OVERRIDE_SPECIFIER_ADDED, K.FUNC_OVERRIDE_SPECIFIER_REMOVED),
    "scoped": (K.ENUM_BECAME_SCOPED, K.ENUM_LOST_SCOPED),
}
_ACCESS = {
    "field": K.FIELD_ACCESS_CHANGED,
    "method": K.METHOD_ACCESS_CHANGED,
    "static": K.VAR_ACCESS_CHANGED,
}
_REMOVED = {
    "field": K.TYPE_FIELD_REMOVED,
    "alias": K.TYPEDEF_REMOVED,
    "static": K.VAR_REMOVED,
    "enum": K.TYPE_REMOVED,
}


def _decode(raw: str) -> _Table:
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return {}
    if not isinstance(obj, dict) or not all(
        isinstance(row, dict) and all(isinstance(v, str) for v in row.values())
        for row in obj.values()
    ):
        return {}
    if len({"record", "variable", "function"} & obj.keys()) != 1:
        return {}
    return obj


def _kind(family: str, prop: str, old: str, new: str) -> K | None:
    if prop == "access":
        return _ACCESS.get(family) if old == "public" else None
    if prop == "final":
        if family == "record":
            return K.TYPE_BECAME_FINAL if new == "1" else K.TYPE_LOST_FINAL
        return K.FUNC_BECAME_FINAL if new == "1" else K.FUNC_LOST_FINAL
    if prop in _FLAGS and {old, new} == {"0", "1"}:
        return _FLAGS[prop][int(new == "0")]
    if prop.startswith("default ") and old:
        return K.PARAM_DEFAULT_VALUE_CHANGED if new else K.PARAM_DEFAULT_VALUE_REMOVED
    if prop == "init" and old:
        return (
            K.FIELD_DEFAULT_INITIALIZER_CHANGED
            if new
            else K.FIELD_DEFAULT_INITIALIZER_REMOVED
        )
    if prop.startswith("enum "):
        return K.ENUM_MEMBER_VALUE_CHANGED
    if family == "static" and prop == "storage":
        return K.VAR_THREAD_LOCAL_CHANGED
    return _DIRECT.get(family, {}).get(prop)


def _pairs(left: _Table, right: _Table) -> Iterator[tuple[str, _Row, _Row | None]]:
    """Match exact overloads first. Only pair a unique residual on both sides."""
    methods: dict[str, list[str]] = defaultdict(list)
    for key in sorted(set(left) ^ set(right)):
        if key.startswith("method "):
            methods[key.partition(" [")[0]].append(key)
    for key in sorted(left):
        other = right.get(key)
        if other is None and key.startswith("method "):
            remaining = methods[key.partition(" [")[0]]
            if len(remaining) == 2:
                other = next((right[k] for k in remaining if k in right), None)
        yield key, left[key], other


def _compare(subject: str, left: _Table, right: _Table) -> Iterator[Change]:
    for key, old, new in _pairs(left, right):
        family, _, member = key.partition(" ")
        symbol = subject
        if member:
            symbol += "::" + member.partition(" [")[0]
        if family == "method":
            symbol += "(" + old.get("params", "") + ")"
        if new is None:
            if old.get("access") != "public":
                continue
            kind = _REMOVED.get(family)
            if family == "method":
                kind = (
                    K.INLINE_FUNCTION_REMOVED
                    if old.get("inline") == "1"
                    else K.FUNC_REMOVED
                )
            if kind:
                yield Change(
                    kind=kind,
                    symbol=symbol,
                    description=f"Specialization lost {family} {symbol}",
                )
            continue
        # A scoped enum may only carry its underlying type. An absent
        # enumerator inventory is not proof that every member disappeared.
        has_values = any(key.startswith("enum ") for key in new)
        for prop in sorted(old):
            if prop.startswith("enum ") and not has_values:
                continue
            if prop not in new and not prop.startswith("enum "):
                continue
            if old.get("access", "public") != "public" and (
                family != "field" or prop not in {"type", "bits", "offset"}
            ):
                continue
            prior, current = old[prop], new.get(prop, "")
            if prior == current:
                continue
            kind = (
                K.ENUM_MEMBER_REMOVED
                if prop not in new
                else _kind(family, prop, prior, current)
            )
            if kind:
                target = (
                    symbol + "::" + prop[5:] if prop.startswith("enum ") else symbol
                )
                yield Change(
                    kind=kind,
                    symbol=target,
                    description=f"Specialization {target} changed {prop}",
                    old_value=prior,
                    new_value=current,
                )
    for key in sorted(right.keys() - left.keys()):
        if key.startswith("field "):
            symbol = subject + "::" + key[6:]
            yield Change(
                kind=K.TYPE_FIELD_ADDED,
                symbol=symbol,
                description=f"Specialization gained field {symbol}",
            )


def replay_changes(before: dict[str, str], after: dict[str, str]) -> Iterator[Change]:
    for subject in sorted(before.keys() & after.keys()):
        if before[subject] == after[subject]:
            continue
        left, right = _decode(before[subject]), _decode(after[subject])
        if left and right:
            yield from _compare(subject, left, right)
