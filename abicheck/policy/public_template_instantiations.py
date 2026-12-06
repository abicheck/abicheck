# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Exported instantiations of public templates that belong to the ``public``
contract (ADR-049's 2026-12 amendment).

A header frontend records concrete declarations. A library that instantiates
``template <class T> struct Registry`` from its public header in its own
``.cpp`` and exports ``Registry<Widget>::instance()`` has no concrete
declaration of that symbol, so the export reads as undeclared and its
findings were scoped out of ``--contract public`` (catalog case180).

The amendment admits such an export when two facts hold:

* **The template is public.** It is named in the snapshot's own table of
  public-header templates (``AbiSnapshot.cxx_template_defaults``, which both
  header backends fill for every class/function/alias/variable template the
  public headers declare, with or without defaults) or by a public
  declaration's own template spelling. Neither the template nor any enclosing
  scope may be an internal namespace (``detail``/``impl``/``internal``).
* **Every template argument is public.** Each type the argument lists name is
  a public type of this surface (its qualified or bare spelling). A builtin
  or a standard abbreviation names no type and passes.

An instantiation that fails either test is left where it was:
``REASON_NOT_EXPORTED``, which the contract evaluator maps to
``UNKNOWN_UNRESOLVED`` rather than a proven exclusion. Nothing is ever
removed from the surface here, so this can only move a finding into the
contract.

Read from the stored snapshot alone, so a live and a stored operand decide
the same way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..compare.internal_namespaces import is_internal_type
from ..model.export_entity_name import (
    EntityName,
    entity_name_components,
    public_template_scopes,
)
from ..model.mangled_name_template_args import collect_type_candidate_identifiers
from ..model.template_default_table import split_template_default_key

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot
    from .public_surface_index import PublicSurface

__all__ = ["admit_public_template_instantiations", "public_template_names"]


def _without_signature(name: str) -> str:
    """A function template's table key spells its signature
    (``api::twice(type-param-0 (type-param-0, int))``); keep the name."""
    op = name.find("operator()")
    start = op + len("operator()") if op != -1 else 0
    paren = name.find("(", start)
    return name if paren == -1 else name[:paren]


def public_template_names(snap: AbiSnapshot) -> frozenset[tuple[str, ...]]:
    """Qualified names (as scope tuples) of the templates the public headers
    declare, from the stored template table and the public declarations."""
    names: set[tuple[str, ...]] = set()
    for key in getattr(snap, "cxx_template_defaults", None) or {}:
        family, name = split_template_default_key(key)
        if family is None or not name:
            continue
        name = _without_signature(name)
        parts = tuple(p.strip() for p in name.split("::") if p.strip())
        if parts:
            names.add(parts)
    names |= public_template_scopes(snap).scopes
    return frozenset(names)


def _matched_template(
    parsed: EntityName, templates: frozenset[tuple[str, ...]]
) -> int | None:
    """The component index of the public template *parsed* instantiates."""
    comps = parsed.components
    for pos in sorted(parsed.template_positions):
        name = comps[pos]
        end = pos if name.startswith("{") else pos + 1  # templated ctor
        if end and comps[:end] in templates:
            return pos
    return None


def _public_type_spellings(surface: PublicSurface) -> frozenset[str]:
    spellings: set[str] = set()
    for name in surface.public_types:
        spellings.add(name)
        spellings.add(name.rsplit("::", 1)[-1])
    return frozenset(spellings)


def _arguments_are_public(parsed: EntityName, public_types: frozenset[str]) -> bool:
    for span in parsed.template_arg_spans:
        for ident in collect_type_candidate_identifiers(span, 1, len(span) - 1):
            if is_internal_type(ident) or ident not in public_types:
                return False
    return True


def public_template_instantiation(
    symbol: str,
    templates: frozenset[tuple[str, ...]],
    public_types: frozenset[str],
) -> str | None:
    """The public template *symbol* instantiates over public arguments, or
    ``None`` when the amendment does not admit it.

    A function-local entity (``_ZZ<encoding>E<name>``, the case180 static) is
    judged by its enclosing function, whose encoding it embeds.
    """
    if symbol.startswith("_ZZ"):
        symbol = "_Z" + symbol[3:]
    parsed = entity_name_components(symbol)
    if parsed is None or not parsed.template_positions:
        return None
    pos = _matched_template(parsed, templates)
    if pos is None:
        return None
    scope = "::".join(c for c in parsed.components[: pos + 1] if not c.startswith("{"))
    if is_internal_type(scope):
        return None
    if not _arguments_are_public(parsed, public_types):
        return None
    return scope


def admit_public_template_instantiations(
    snap: AbiSnapshot, surface: PublicSurface
) -> PublicSurface:
    """Add each undeclared export the amendment admits to
    ``surface.public_symbols``; return *surface*.

    Only the exports the surface already proved undeclared are examined
    (``undeclared_export_symbols``, set only with header provenance), so a
    run without a public-header set changes nothing.
    """
    if not surface.resolvable or not surface.undeclared_export_symbols:
        return surface
    templates = public_template_names(snap)
    if not templates:
        return surface
    public_types = _public_type_spellings(surface)
    surface.public_symbols |= {
        sym
        for sym in surface.undeclared_export_symbols
        if public_template_instantiation(sym, templates, public_types) is not None
    }
    return surface
