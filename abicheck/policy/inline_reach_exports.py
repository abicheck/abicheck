# SPDX-License-Identifier: Apache-2.0
"""Exports public inline and template bodies reach belong to the ``public``
contract (ADR-049's 2026-12-12 amendment).

A body written in a public header is compiled into each consumer that uses
it, so every export the body calls, takes the address of or reads is
referenced by consumer binaries. The internal-namespace rule and the
2026-12-06 template-instantiation tests keep such exports out of the
contract when they are not themselves public declarations:
``detail::ops<int>::apply`` reached from ``box<T>::run``, or the
``table::init_impl<detail::default_host_policy, float>`` instantiation a
public constructor template calls. Retyping one broke consumers
(``undefined symbol``) while ``compare`` exited 0 or 2.

An export is admitted when all of the following hold:

1. The snapshot carries the inline-reach fact
   (:attr:`~abicheck.model.snapshot.AbiSnapshot.cxx_inline_reach`). Clang and
   the CastXML Clang join can record it. ``None`` admits nothing.
2. The export is a reached declaration: its linkage name is one the
   compiler resolved a body's reference to (``symbols``: the called
   overload, never an uncalled sibling), or its family name (qualified,
   template arguments stripped; a constructor reads as ``Class::Class``)
   is a reached template family (``reached``). Every exported instantiation
   of a reached template family is admitted: which instantiation a
   dependent body selects is the consumer's choice, and the library's
   explicit instantiations are the ones it offers.
3. The binary exports the name.

Read from the stored snapshot alone, so a live and a stored operand decide
the same way. It only adds roots.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..compare.export_names import default_export_names
from ..model.export_entity_name import entity_name_components
from ..model.inline_reach import OPERATOR_SPELLINGS, family_name
from ..model.symbol_ownership import DEFAULT_INTERNAL_NAMESPACES

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot
    from .public_surface_index import PublicSurface

__all__ = [
    "INLINE_REACH_NOT_COLLECTED",
    "INLINE_REACH_PARTIAL",
    "inline_reach_scope_note",
    "inline_reach_scope_notes",
    "inline_reached_exports",
]

#: Scope notes (``surface_scope.notes``) for a side whose undeclared internal
#: or template exports were judged without complete inline-reach evidence.
INLINE_REACH_NOT_COLLECTED = "inline-reach-not-collected"
INLINE_REACH_PARTIAL = "inline-reach-partial"


def _export_family(symbol: str) -> tuple[str, bool] | None:
    """The family name of an Itanium export and whether it is a template
    instantiation; ``None`` for a form the parser does not model."""
    # default_export_names already strips Mach-O's extra leading underscore.
    parsed = entity_name_components(symbol)
    if parsed is None:
        return None
    family = family_name(parsed.components)
    return None if family is None else (family, bool(parsed.template_positions))


#: ``operator+`` -> its Itanium codes (unary and binary forms share a name).
_OPERATOR_CODES: dict[str, set[str]] = {}
for _code, _spelling in OPERATOR_SPELLINGS.items():
    _OPERATOR_CODES.setdefault("operator" + _spelling, set()).add(_code)


def _mangled_leaf(leaf: str) -> str:
    """The part of an Itanium name a source leaf always contributes: its
    identifier (a destructor's class name), or an operator's one code. An
    operator spelled by two codes falls back to the empty text, which every
    symbol contains."""
    codes = _OPERATOR_CODES.get(leaf)
    if codes is not None:
        return next(iter(codes)) if len(codes) == 1 else ""
    return leaf.lstrip("~")


def inline_reached_exports(snap: AbiSnapshot) -> dict[str, str]:
    """Each export a public inline/template body reaches, and that body."""
    reach = getattr(snap, "cxx_inline_reach", None)
    if reach is None or not (reach.reached or reach.symbols):
        return {}
    reached, symbols = reach.reached, reach.symbols
    leaves = {_mangled_leaf(name.rsplit("::", 1)[-1]) for name in reached}
    admitted: dict[str, str] = {}
    for symbol in default_export_names(snap) or ():
        # Clang spells a Mach-O linkage name with the platform's extra
        # leading underscore, which the export names have dropped.
        body = symbols.get(symbol) or symbols.get("_" + symbol)
        if body is not None:
            admitted[symbol] = body
            continue
        if not reached:
            continue
        # Cheap pre-filter: an Itanium name spells each source name with its
        # length (an operator by its code), so a reached family's leaf must
        # occur in the symbol.
        if not any(leaf in symbol for leaf in leaves):
            continue
        parsed = _export_family(symbol)
        if parsed is not None and (body := reached.get(parsed[0])) is not None:
            admitted[symbol] = body
    return admitted


def _is_inline_reach_candidate(symbol: str) -> bool:
    parsed = _export_family(symbol)
    if parsed is None:
        return False
    family, templated = parsed
    scopes = family.split("::")[:-1]
    return templated or any(s in DEFAULT_INTERNAL_NAMESPACES for s in scopes)


def inline_reach_scope_note(snap: AbiSnapshot, surface: PublicSurface) -> str | None:
    """The scope note for *snap* when its inline-reach evidence is missing or
    partial and it matters: an export stayed outside the public surface that
    the amendment could have admitted (an internal-namespace entity or a
    template instantiation). ``None`` otherwise."""
    if not (surface.resolvable and surface.has_provenance):
        return None
    reach = getattr(snap, "cxx_inline_reach", None)
    if reach is not None and reach.complete:
        return None
    outside = (default_export_names(snap) or set()) - surface.public_symbols
    if not any(_is_inline_reach_candidate(sym) for sym in outside):
        return None
    return INLINE_REACH_NOT_COLLECTED if reach is None else INLINE_REACH_PARTIAL


def inline_reach_scope_notes(
    *sides: tuple[AbiSnapshot, PublicSurface],
) -> list[str]:
    """The notes of :func:`inline_reach_scope_note` that apply, per side."""
    return [
        note
        for snap, surface in sides
        if (note := inline_reach_scope_note(snap, surface))
    ]
