# SPDX-License-Identifier: Apache-2.0
"""Declarations public inline and template bodies reach (ADR-049's
2026-12-12 amendment).

A body written in a public header is compiled into every consumer that uses
it. When such a body calls, takes the address of or reads an entity the
library exports, every consumer references that export, so the export is
part of the public contract even when it lives in an internal namespace or
is an instantiation of an internal template that no public declaration
names.

:class:`InlineReach` is the stored fact. ``reached`` maps each reached
entity's *family name* (qualified, every template argument list stripped:
``lib::detail::ops::apply`` for ``lib::detail::ops<int>::apply(int)``) to
one public body that reaches it. ``unresolved`` lists the spellings of
references the collector saw but could not resolve to a declaration
(typically a dependent call through a member of an unknown base), so a
partial collection never reads as a complete one.

``AbiSnapshot.cxx_inline_reach is None`` means the fact was not collected:
the castxml backend cannot see function bodies, and older snapshots predate
the fact. That is never the same as an empty :class:`InlineReach`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

__all__ = [
    "OPERATOR_SPELLINGS",
    "InlineReach",
    "family_name",
    "merge_inline_reach",
]


@dataclass(frozen=True)
class InlineReach:
    """Entities reached from public inline/template bodies (see module doc)."""

    reached: Mapping[str, str] = field(default_factory=dict)
    unresolved: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """Every reference the collector saw was resolved."""
        return not self.unresolved

    def to_json(self) -> dict[str, object]:
        return {
            "reached": dict(sorted(self.reached.items())),
            "unresolved": sorted(set(self.unresolved)),
        }

    @classmethod
    def from_json(cls, value: object) -> InlineReach:
        # Both fields are required: a writer always emits both, and a
        # truncated ``{}`` must not read as a complete, empty collection.
        if not isinstance(value, Mapping) or set(value) != {"reached", "unresolved"}:
            raise TypeError(
                "expected an inline-reach object with reached and unresolved"
            )
        reached = value["reached"]
        unresolved = value["unresolved"]
        if not isinstance(reached, Mapping) or not all(
            isinstance(k, str) and k and isinstance(v, str) for k, v in reached.items()
        ):
            raise TypeError("expected reached entity names mapped to a body name")
        if not isinstance(unresolved, (list, tuple)) or not all(
            isinstance(s, str) for s in unresolved
        ):
            raise TypeError("expected a list of unresolved reference spellings")
        return cls(
            reached=dict(sorted(reached.items())),
            unresolved=tuple(sorted(set(unresolved))),
        )


#: The ``unresolved`` entry a merge records when one translation unit
#: collected no inline-reach evidence while another did.
NOT_COLLECTED_IN_ONE_UNIT = "<inline reach not collected in one translation unit>"


def merge_inline_reach(parts: Iterable[InlineReach | None]) -> InlineReach | None:
    """Union of per-unit facts. ``None`` when no unit collected the fact; a
    unit without it makes the union explicitly partial, never complete."""
    reached: dict[str, str] = {}
    unresolved: set[str] = set()
    seen = missing = False
    for part in parts:
        if part is None:
            missing = True
            continue
        seen = True
        for name, body in part.reached.items():
            reached.setdefault(name, body)
        unresolved.update(part.unresolved)
    if not seen:
        return None
    if missing:
        unresolved.add(NOT_COLLECTED_IN_ONE_UNIT)
    return InlineReach(dict(sorted(reached.items())), tuple(sorted(unresolved)))


#: Itanium operator codes (``<operator-name>``) and the spelling Clang gives
#: the declaration after ``operator`` (unary and binary forms share a name).
OPERATOR_SPELLINGS: dict[str, str] = {
    "nw": " new", "na": " new[]", "dl": " delete", "da": " delete[]",
    "aw": " co_await", "ps": "+", "ng": "-", "ad": "&", "de": "*", "co": "~",
    "pl": "+", "mi": "-", "ml": "*", "dv": "/", "rm": "%", "an": "&", "or": "|",
    "eo": "^", "aS": "=", "pL": "+=", "mI": "-=", "mL": "*=", "dV": "/=",
    "rM": "%=", "aN": "&=", "oR": "|=", "eO": "^=", "ls": "<<", "rs": ">>",
    "lS": "<<=", "rS": ">>=", "eq": "==", "ne": "!=", "lt": "<", "gt": ">",
    "le": "<=", "ge": ">=", "ss": "<=>", "nt": "!", "aa": "&&", "oo": "||",
    "pp": "++", "mm": "--", "cm": ",", "pm": "->*", "pt": "->", "cl": "()",
    "ix": "[]",
}  # fmt: skip


def _strip_template_arguments(spelling: str) -> str:
    out: list[str] = []
    depth = 0
    for ch in spelling:
        if ch == "<":
            depth += 1
        elif ch == ">" and depth:
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def family_name(components: Iterable[str]) -> str | None:
    """The family name of a structurally parsed export (bare components,
    template arguments already stripped): a constructor reads as its class's
    leaf, a destructor as ``~leaf``, an operator as Clang names its
    declaration (``{op:pl}`` -> ``operator+``). ``None`` for a conversion
    operator, a literal operator or an unresolved substitution."""
    parts: list[str] = []
    for comp in components:
        if comp == "{ctor}":
            if not parts:
                return None
            parts.append(parts[-1])
        elif comp == "{dtor}":
            if not parts:
                return None
            parts.append("~" + parts[-1])
        elif comp.startswith("{op:") and comp[4:-1] in OPERATOR_SPELLINGS:
            parts.append("operator" + OPERATOR_SPELLINGS[comp[4:-1]])
        elif comp.startswith("{"):
            return None
        else:
            parts.append(_strip_template_arguments(comp))
    return "::".join(parts) if parts else None
