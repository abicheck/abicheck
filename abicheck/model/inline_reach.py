# SPDX-License-Identifier: Apache-2.0
"""Declarations public inline and template bodies reach (ADR-049's
2026-12-12 amendment).

A body written in a public header is compiled into every consumer that uses
it. When such a body calls, takes the address of or reads an entity the
library exports, every consumer references that export, so the export is
part of the public contract even when it lives in an internal namespace or
is an instantiation of an internal template that no public declaration
names.

:class:`InlineReach` is the stored fact. ``symbols`` maps the linkage name
of each reached concrete declaration (the overload or instantiation the
compiler selected, ``_ZN3lib6detail1fEi``) to one public body that reaches
it. ``reached`` maps the *family name* (qualified, every template argument
list stripped: ``lib::detail::ops::apply`` for
``lib::detail::ops<int>::apply(int)``) of each reached declaration that has
no linkage name of its own -- a template, or a member of a class template
whose instantiation a dependent body selects per consumer. ``unresolved``
lists the spellings of
references the collector saw but could not resolve to a declaration
(typically a dependent call through a member of an unknown base), so a
partial collection never reads as a complete one.

``private_access`` tells which private member functions only the library can
name (``extract/headers/clang/private_access.py``).

``AbiSnapshot.cxx_inline_reach is None`` means the fact was not collected:
a CastXML run without its Clang join and snapshots predating the fact
leave it absent. That is never the same as an empty :class:`InlineReach`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

__all__ = [
    "FRIEND_CLASS",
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
    symbols: Mapping[str, str] = field(default_factory=dict)
    #: Private member function -> the friends that the headers leave undefined.
    #: ``None`` for a member that a consumer can name, or for the whole field
    #: when it was not collected.
    private_access: Mapping[str, tuple[str, ...] | None] | None = None

    @property
    def complete(self) -> bool:
        """Every reference the collector saw was resolved."""
        return not self.unresolved

    def to_json(self) -> dict[str, object]:
        document: dict[str, object] = {
            "reached": dict(sorted(self.reached.items())),
            "symbols": dict(sorted(self.symbols.items())),
            "unresolved": sorted(set(self.unresolved)),
        }
        if self.private_access is not None:
            document["private_access"] = {
                symbol: None if friends is None else sorted(friends)
                for symbol, friends in sorted(self.private_access.items())
            }
        return document

    @classmethod
    def from_json(cls, value: object) -> InlineReach:
        # Every field but the later ``private_access`` is required: a writer always
        # emits them, and a truncated ``{}`` must not read as a complete, empty
        # collection.
        if not isinstance(value, Mapping) or set(value) - {_PRIVATE} != _FIELDS:
            raise TypeError(
                "expected an inline-reach object with reached, symbols and unresolved"
            )
        reached = _names_to_bodies(value["reached"], "reached entity names")
        symbols = _names_to_bodies(value["symbols"], "reached linkage names")
        unresolved = value["unresolved"]
        if not isinstance(unresolved, (list, tuple)) or not all(
            isinstance(s, str) for s in unresolved
        ):
            raise TypeError("expected a list of unresolved reference spellings")
        return cls(
            reached=reached,
            unresolved=tuple(sorted(set(unresolved))),
            symbols=symbols,
            private_access=_private_access(value.get(_PRIVATE)),
        )


#: Prefix of a friend class in :attr:`InlineReach.private_access`; a friend
#: function is its linkage name.
FRIEND_CLASS = "class "
_PRIVATE = "private_access"
_FIELDS = frozenset({"reached", "symbols", "unresolved"})


def _names_to_bodies(value: object, what: str) -> dict[str, str]:
    if not isinstance(value, Mapping) or not all(
        isinstance(k, str) and k and isinstance(v, str) for k, v in value.items()
    ):
        raise TypeError(f"expected {what} mapped to a body name")
    return dict(sorted(value.items()))


def _private_access(value: object) -> dict[str, tuple[str, ...] | None] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise TypeError("expected private members mapped to undefined friends")
    found: dict[str, tuple[str, ...] | None] = {}
    for symbol, friends in value.items():
        if friends is not None and not (
            isinstance(friends, (list, tuple))
            and all(isinstance(name, str) for name in friends)
        ):
            raise TypeError("expected private members mapped to undefined friends")
        found[str(symbol)] = None if friends is None else tuple(sorted(friends))
    return dict(sorted(found.items()))


#: The ``unresolved`` entry a merge records when one translation unit
#: collected no inline-reach evidence while another did.
NOT_COLLECTED_IN_ONE_UNIT = "<inline reach not collected in one translation unit>"


def merge_inline_reach(parts: Iterable[InlineReach | None]) -> InlineReach | None:
    """Union of per-unit facts. ``None`` when no unit collected the fact; a
    unit without it makes the union explicitly partial, never complete."""
    reached: dict[str, str] = {}
    symbols: dict[str, str] = {}
    unresolved: set[str] = set()
    access: dict[str, tuple[str, ...] | None] | None = {}
    seen = missing = False
    for part in parts:
        access = _merged_access(access, part)
        if part is None:
            missing = True
            continue
        seen = True
        for name, body in part.reached.items():
            reached.setdefault(name, body)
        for name, body in part.symbols.items():
            symbols.setdefault(name, body)
        unresolved.update(part.unresolved)
    if not seen:
        return None
    if missing:
        unresolved.add(NOT_COLLECTED_IN_ONE_UNIT)
    return InlineReach(
        dict(sorted(reached.items())),
        tuple(sorted(unresolved)),
        dict(sorted(symbols.items())),
        access,
    )


def _merged_access(
    merged: dict[str, tuple[str, ...] | None] | None, part: InlineReach | None
) -> dict[str, tuple[str, ...] | None] | None:
    """A member is closed when it is closed in every unit that declares it."""
    if merged is None or part is None or part.private_access is None:
        return None
    for symbol, friends in part.private_access.items():
        before = merged.get(symbol, ())
        merged[symbol] = (
            None
            if friends is None or before is None
            else tuple(sorted({*before, *friends}))
        )
    return merged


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
