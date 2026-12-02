# SPDX-License-Identifier: Apache-2.0
"""Use paired declaration evidence to resolve supported parameter spellings."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..model.availability import FactStatus

if TYPE_CHECKING:
    from ..model.declarations import Function, Param
    from .function_signature import FunctionSignature

_DIRECT_NAMED_TYPE = re.compile(
    r"(?P<prefix>(?:(?:enum|const|volatile)\s+)*)"
    r"(?P<name>(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?P<tail>(?:\s+(?:const|volatile))*\s*"
    r"(?:&&|&|\*(?:\s*(?:const|volatile))*)?)"
)


def _enum_spelling(param: Param, enum_names: frozenset[str]) -> str | None:
    fact = param.type_identities_fact
    if fact is None or fact.status is not FactStatus.PRESENT:
        return None
    identities = fact.value
    if identities is None or len(identities) != 1 or identities[0] not in enum_names:
        return None
    match = _DIRECT_NAMED_TYPE.fullmatch(param.type.strip())
    if match is None:
        return None
    identity = identities[0]
    written = match["name"]
    relative = written.removeprefix("::")
    if identity != relative and (
        written.startswith("::") or not identity.endswith("::" + relative)
    ):
        return None
    cv = "".join(word + " " for word in match["prefix"].split() if word != "enum")
    tail = match["tail"].strip()
    return f"{cv}enum {identity}" + (f" {tail}" if tail else "")


def enum_parameter_spellings(
    function: Function, enum_names: frozenset[str]
) -> tuple[str | None, ...] | None:
    """Canonical direct enum slots from exact names captured by the producer."""
    if not enum_names or not function.is_extern_c:
        return None
    resolved = tuple(_enum_spelling(param, enum_names) for param in function.params)
    return resolved if any(resolved) else None


def paired_parameter_spellings(
    old: FunctionSignature,
    new: FunctionSignature,
    before: tuple[str, ...],
    after: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Apply each resolution only where both sides established it."""
    if not (old.is_extern_c and new.is_extern_c):
        return before, after
    for left, right in (
        (old.resolved_pack_index_types, new.resolved_pack_index_types),
        (old.resolved_enum_types, new.resolved_enum_types),
    ):
        if left and right and len(left) == len(right) == len(before) == len(after):
            pairs = tuple(zip(before, after, left, right, strict=True))
            before = tuple(a if a and b else written for written, _, a, b in pairs)
            after = tuple(b if a and b else written for _, written, a, b in pairs)
    return before, after
