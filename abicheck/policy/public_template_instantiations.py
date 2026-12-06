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
  public-header templates (``AbiSnapshot.cxx_template_defaults``: the clang
  backend's own scan, or castxml's clang semantics join when one ran) or by
  a public declaration's own template spelling. A free operator template is
  not matched and stays unresolved. Neither the template nor any enclosing
  scope may be an internal namespace (``detail``/``impl``/``internal``).
* **Every template argument is public.** Each type the argument list names,
  read from the demangled symbol so substitutions resolve to their qualified
  identity and a non-type argument's type is seen (``(api::Hidden)7``), is a
  public type of this surface by its qualified spelling. A builtin or a
  ``std::`` type passes; a bare leaf of another public type proves nothing.

An instantiation that fails either test is left where it was:
``REASON_NOT_EXPORTED``, which the contract evaluator maps to
``UNKNOWN_UNRESOLVED`` rather than a proven exclusion. Nothing is ever
removed from the surface here, so this can only move a finding into the
contract.

Read from the stored snapshot alone, so a live and a stored operand decide
the same way.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..compare.internal_namespaces import is_internal_type
from ..demangle import demangle
from ..model.export_entity_name import (
    EntityName,
    entity_name_components,
    public_template_scopes,
)
from ..model.qualified_name_split import skip_template_arguments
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
    """The component index of the public template *parsed* instantiates.

    A templated constructor/destructor is judged by its class; any other
    marker (an operator template) is not matched, so it stays unadmitted.
    """
    comps = parsed.components
    for pos in sorted(parsed.template_positions):
        name = comps[pos]
        if name in ("{ctor}", "{dtor}"):
            end = pos
        elif name.startswith("{"):
            continue
        else:
            end = pos + 1
        if end and comps[:end] in templates:
            return pos
    return None


_IDENT = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
# Words of a demangled argument list that name no user type.
_NOT_A_TYPE = frozenset(
    "const volatile unsigned signed char short int long float double bool void "
    "wchar_t char8_t char16_t char32_t __int128 __float128 true false nullptr "
    "decltype sizeof alignof".split()
)


def _argument_list(symbol: str, scope: str) -> str | None:
    """The demangled template argument list following *scope*."""
    text = demangle(symbol)
    if not text:
        return None
    at = text.find(scope + "<")
    if at == -1:
        return None
    start = at + len(scope)
    end = skip_template_arguments(text, start)
    return text[start + 1 : end - 1] if end > start + 1 else None


def _arguments_are_public(arguments: str, public_types: frozenset[str]) -> bool:
    for ident in _IDENT.findall(arguments):
        if ident in _NOT_A_TYPE or ident.startswith("std::"):
            continue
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
    original = symbol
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
    owner = "::".join(parsed.components[: pos + 1])
    arguments = _argument_list(original, owner)
    if arguments is None or not _arguments_are_public(arguments, public_types):
        return None
    return scope


def _qualified_public_types(names: set[str]) -> frozenset[str]:
    """The surface's public type names usable as qualified identities.

    The closure also records a record's bare ``RecordType.name``; a bare
    ``Widget`` may only stand for a global-scope type, so it is dropped
    whenever some public ``ns::Widget`` shares its leaf (a global ``Widget``
    is then unproven and stays unadmitted).
    """
    leaves = {n.rsplit("::", 1)[-1] for n in names if "::" in n}
    return frozenset(n for n in names if "::" in n or n not in leaves)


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
    public_types = _qualified_public_types(surface.public_types)
    surface.public_symbols |= {
        sym
        for sym in surface.undeclared_export_symbols
        if public_template_instantiation(sym, templates, public_types) is not None
    }
    return surface
