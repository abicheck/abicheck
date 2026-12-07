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

from ..compare.export_names import default_export_names
from ..compare.internal_namespaces import is_internal_type
from ..demangle import demangle
from ..model.cxx_artifact_symbols import cxx_class_artifact_kind
from ..model.export_entity_name import (
    EntityName,
    entity_name_components,
    public_template_scopes,
)
from ..model.msvc_template_name import MsvcTemplateEntity, msvc_template_entity
from ..model.qualified_name_split import skip_template_arguments
from ..model.template_default_table import split_template_default_key
from ..model.vocabulary import ScopeOrigin

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot
    from .public_surface_index import PublicSurface

__all__ = [
    "admit_public_template_instantiations",
    "admitted_template_exports",
    "public_template_names",
]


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
    parsed: EntityName | MsvcTemplateEntity, templates: frozenset[tuple[str, ...]]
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


def _entity_text(text: str) -> str | None:
    """The qualified entity name of demangled *text*: the run before its
    top-level parameter list, after any return type (``None`` when the
    spelling cannot be split structurally, e.g. an operator)."""
    depth = 0
    i = 0
    start = 0
    while i < len(text):
        ch = text[i]
        if depth == 0 and text.startswith("operator", i):
            # an operator token's own punctuation (``operator<``,
            # ``operator()``) is not structure: skip to its parameter list
            i += len("operator")
            if text.startswith("()", i):
                i += 2
            while i < len(text) and text[i] != "(":
                i += 1
            break
        if ch == "<" and depth == 0:
            end = skip_template_arguments(text, i)
            if end <= i:
                return None
            i = end
            continue
        if ch == "(":
            if depth == 0:
                break
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == " " and depth == 0:
            start = i + 1
        i += 1
    entity = text[start:i]
    return entity or None


def _argument_lists(symbol: str) -> list[str] | None:
    """Every template argument list of the instantiated entity in *symbol*,
    read from its demangled name (never from its return type)."""
    text = demangle(symbol)
    entity = _entity_text(text) if text else None
    if entity is None:
        return None
    lists: list[str] = []
    cut = entity.find("operator")
    if cut != -1:
        entity = entity[:cut]
    i = 0
    while i < len(entity):
        if entity[i] == "<":
            end = skip_template_arguments(entity, i)
            if end <= i + 1:
                return None
            lists.append(entity[i + 1 : end - 1])
            i = end
        else:
            i += 1
    return lists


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
    if symbol.startswith("?"):
        return _msvc_instantiation(symbol, templates, public_types)
    if symbol.startswith("__Z"):
        # Mach-O prefixes every C-level name with ``_``
        symbol = symbol[1:]
    original = symbol
    if symbol.startswith("_ZZ"):
        symbol = "_Z" + symbol[3:]
    parsed = entity_name_components(symbol)
    if parsed is None or not parsed.template_positions:
        return None
    pos = _matched_template(parsed, templates)
    if pos is None or any(
        parsed.components[p].startswith("{")
        and parsed.components[p] not in ("{ctor}", "{dtor}")
        for p in parsed.template_positions
    ):
        return None
    scope = "::".join(c for c in parsed.components[: pos + 1] if not c.startswith("{"))
    if is_internal_type(scope):
        return None
    lists = _argument_lists(original)
    if not lists or not all(_arguments_are_public(a, public_types) for a in lists):
        return None
    return scope


def _msvc_instantiation(
    symbol: str,
    templates: frozenset[tuple[str, ...]],
    public_types: frozenset[str],
) -> str | None:
    """The MSVC-decorated reading of :func:`public_template_instantiation`."""
    parsed = msvc_template_entity(symbol)
    if parsed is None:
        return None
    pos = _matched_template(parsed, templates)
    if pos is None:
        return None
    scope = "::".join(c for c in parsed.components[: pos + 1] if not c.startswith("{"))
    if is_internal_type(scope):
        return None
    if not all(
        _arguments_are_public(", ".join(args), public_types)
        for args in parsed.arguments
    ):
        return None
    return scope


def _qualified_public_types(
    names: set[str], global_records: frozenset[str] = frozenset()
) -> frozenset[str]:
    """The surface's public type names usable as qualified identities.

    The closure also records a namespaced record's bare ``RecordType.name``.
    A bare ``Widget`` stands only for a global-scope type, so when some
    public ``ns::Widget`` shares its leaf it is kept only if
    *global_records* proves a global ``Widget`` (a header record with no
    enclosing scope).
    """
    leaves = {n.rsplit("::", 1)[-1] for n in names if "::" in n}
    return frozenset(
        n for n in names if "::" in n or n not in leaves or n in global_records
    )


def _global_records(snap: AbiSnapshot) -> frozenset[str]:
    """Bare names of header records declared at global scope: a header
    backend fills ``qualified_name`` for every namespaced or nested record,
    so a header record without one has no enclosing scope."""
    return frozenset(
        t.name
        for t in snap.declarations.types
        if t.qualified_name is None
        and "::" not in t.name
        and t.origin == ScopeOrigin.PUBLIC_HEADER
    )


#: Class-metadata special names whose operand is the class's own type
#: encoding (``_ZTV1BI1WE`` is the vtable of ``B<W>``).
_CLASS_METADATA_PREFIXES = ("_ZTV", "_ZTI", "_ZTS", "_ZTT")
#: Call-offset fields per thunk kind: ``h<n>_`` and ``v<n>_<n>_``.
_THUNK_OFFSET_FIELDS = {"h": 1, "v": 2}


def artifact_subject(symbol: str) -> str | None:
    """The mangled entity a class artifact *symbol* belongs to, judged in
    its place: a vtable/typeinfo/typeinfo name/VTT names its class
    (``_ZTV1BI1WE`` -> ``_Z1BI1WE``), a thunk its target function
    (``_ZThn8_N1BI1WED1Ev`` -> ``_ZN1BI1WED1Ev``). Any other symbol is its
    own subject; a construction vtable or a malformed thunk has none.
    """
    if symbol.startswith(_CLASS_METADATA_PREFIXES):
        return "_Z" + symbol[4:]
    if not symbol.startswith(("_ZTh", "_ZTv", "_ZTc")):
        return None if symbol.startswith("_ZTC") else symbol
    i = 3
    offsets = 2 if symbol[3] == "c" else 1
    if offsets == 2:
        i += 1
    for _ in range(offsets):
        fields = _THUNK_OFFSET_FIELDS.get(symbol[i : i + 1])
        if fields is None:
            return None
        i += 1
        for _ in range(fields):
            end = symbol.find("_", i)
            if end < 0:
                return None
            i = end + 1
    return "_Z" + symbol[i:] if i < len(symbol) else None


def _class_artifact_exports(snap: AbiSnapshot, surface: PublicSurface) -> set[str]:
    """Exported class artifacts (structors, vtables, typeinfo, typeinfo
    names, VTTs, thunks) the surface has not placed.

    ``undeclared_export_symbols`` exempts class artifacts (each is the
    artifact of its class's declaration), so a public instantiation's
    artifacts were neither public nor undeclared and a removal read
    ``UNKNOWN_UNRESOLVED`` under the public contract.
    """
    if not surface.has_provenance:
        return set()
    names = default_export_names(snap) or set()
    return {
        sym
        for sym in names - surface.public_symbols
        if cxx_class_artifact_kind(sym) is not None
    }


def admitted_template_exports(
    snap: AbiSnapshot, surface: PublicSurface
) -> dict[str, str]:
    """Each export the amendment admits, with the public template it
    instantiates.

    Examined: the exports the surface already proved undeclared
    (``undeclared_export_symbols``, set only with header provenance), and
    the exported class artifacts of a header-provenanced run, each judged
    by its subject (:func:`_class_artifact_exports`, :func:`artifact_subject`).
    A run without a public-header set admits nothing.
    """
    if not surface.resolvable:
        return {}
    candidates = surface.undeclared_export_symbols | _class_artifact_exports(
        snap, surface
    )
    if not candidates:
        return {}
    templates = public_template_names(snap)
    if not templates:
        return {}
    public_types = _qualified_public_types(surface.public_types, _global_records(snap))
    admitted: dict[str, str] = {}
    for sym in candidates:
        subject = artifact_subject(sym)
        scope = (
            public_template_instantiation(subject, templates, public_types)
            if subject is not None
            else None
        )
        if scope is not None:
            admitted[sym] = scope
    return admitted


def admit_public_template_instantiations(
    snap: AbiSnapshot, surface: PublicSurface
) -> PublicSurface:
    """Add each export the amendment admits (:func:`admitted_template_exports`)
    to ``surface.public_symbols``; return *surface*."""
    surface.public_symbols |= admitted_template_exports(snap, surface).keys()
    return surface
