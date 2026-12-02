# SPDX-License-Identifier: Apache-2.0
"""Use paired declaration evidence to resolve supported parameter spellings."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model.availability import FactStatus
from ..model.vocabulary import ParamKind

if TYPE_CHECKING:
    from ..model.declarations import Function, Param
    from ..model.snapshot import AbiSnapshot

_DIRECT_NAMED_TYPE = re.compile(
    r"(?P<prefix>(?:(?:enum|const|volatile)\s+)*)"
    r"(?P<name>(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?P<tail>(?:\s+(?:const|volatile))*\s*"
    r"(?:&&|&|\*(?:\s*(?:const|volatile))*)?)"
)
_GLOBAL_NAME = re.compile(r"(?:::)?([A-Za-z_]\w*)")
_FUNCTION_POINTER = re.compile(r"([^()]+)\(\s*\*\s*\)\s*\(([^()]*)\)")
_BUILTIN_TYPES = frozenset(
    "void bool _Bool char short int long signed unsigned float double const volatile".split()
)
_TYPE_PUNCTUATION = re.compile(r"([*,()])")


@dataclass(frozen=True)
class HeaderParameterEvidence:
    enum_names: frozenset[str]
    aliases: Mapping[str, str]

    @classmethod
    def from_snapshot(
        cls, snapshot: AbiSnapshot | None
    ) -> HeaderParameterEvidence | None:
        if snapshot is None or not snapshot.from_headers:
            return None
        declarations = snapshot.declarations
        names = frozenset(
            e.qualified_name or e.name for e in declarations.enums if e.name
        )
        aliases = declarations.typedefs_qualified
        return cls(names, aliases)


def _callback_spelling(param: Param, aliases: Mapping[str, str]) -> str | None:
    kind = param.kind_fact
    if kind is None or not kind.is_present or kind.value != ParamKind.POINTER:
        return None
    written = param.type.strip()
    if "(" not in written:
        alias = _GLOBAL_NAME.fullmatch(written)
        if alias is None:
            return None
        written = aliases.get(alias[1], "")
    match = _FUNCTION_POINTER.fullmatch(written)
    if match is None or not match[2].strip():
        return None
    # Keep this proof to ordinary pointers built from fundamental types. Names,
    # calling convention attributes and nested declarators require richer facts.
    words = re.findall(r"[^\s*,]+", f"{match[1]} {match[2]}")
    if not _BUILTIN_TYPES.issuperset(words):
        return None
    return " ".join(_TYPE_PUNCTUATION.sub(r" \1 ", written).split())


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


def callback_parameter_spellings(
    function: Function, aliases: Mapping[str, str]
) -> tuple[str | None, ...] | None:
    """Use global aliases only where the function's declaration scope is known."""
    identity = function.entity_id
    if identity is None or identity.scope or not function.is_extern_c:
        return None
    resolved = tuple(_callback_spelling(param, aliases) for param in function.params)
    return resolved if any(resolved) else None


def paired_callback_spellings(
    before: tuple[str, ...],
    after: tuple[str, ...],
    left: tuple[str | None, ...] | None,
    right: tuple[str | None, ...] | None,
) -> tuple[str, ...]:
    """Align a respelling only when both declarations establish the same pointer."""
    if (
        not left
        or not right
        or not len(left) == len(right) == len(before) == len(after)
    ):
        return after
    return tuple(
        old if a is not None and a == b else new
        for old, new, a, b in zip(before, after, left, right, strict=True)
    )


def paired_parameter_spellings(
    before: tuple[str, ...],
    after: tuple[str, ...],
    *resolutions: tuple[tuple[str | None, ...] | None, tuple[str | None, ...] | None],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Apply each resolution only where both sides established it."""
    for left, right in resolutions:
        if left and right and len(left) == len(right) == len(before) == len(after):
            pairs = tuple(zip(before, after, left, right, strict=True))
            before = tuple(a if a and b else written for written, _, a, b in pairs)
            after = tuple(b if a and b else written for _, written, a, b in pairs)
    return before, after
