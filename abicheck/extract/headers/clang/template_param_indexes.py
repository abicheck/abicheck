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

"""One raw clang AST's three template-parameter indexes, bundled and frozen.

A leaf beside ``templates.py`` rather than more lines inside it. That module
carries an ``architecture/debt.yaml`` ``no_growth`` baseline, and ``AGENTS.md``
is explicit that the way to respect one is to "move responsibility out to a
properly-owned module, never to trim the file to fit" -- so the responsibility
this adds (bundling the three indexes into one shareable, deeply read-only
value) gets its own owner. The dependency runs one way only, this module onto
``templates.py``; ``templates.py`` takes nothing back from here, spelling its
own widened parameter annotations as the bare ``Mapping``/``Sequence`` pair
instead of importing the aliases below.

The three builders themselves stay exactly where they are, and keep returning
the plain mutable dicts their direct callers and tests already expect (see
``extract.headers.clang.vtable``'s re-exports). Nothing here migrates that contract; it
adds a narrow immutable view for one new shared consumer.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .ast_inner import ast_inner
from .source_spans import source_span_reader
from .template_decl_walk import ClassTemplateDecls
from .template_default_spelling import _template_param_default_spellings
from .templates import (
    _index_template_param_defaults,
    _index_template_param_kinds,
    _index_template_param_names,
    _register_all,
    _template_param_names,
    _translate_dependent_defaults,
    class_template_decls,
)

_source_span_reader = source_span_reader

#: One position's worth of template-parameter metadata, as the three indexes
#: above spell it. Aliased so the widened consumer signatures below read as
#: one concept rather than three repetitions of a nested generic.
TemplateParamRow = Sequence[str | None]
TemplateParamIndex = Mapping[str, TemplateParamRow]


@dataclass(frozen=True)
class TemplateParamIndexes:
    """The three template-parameter indexes of ONE raw clang AST, together.

    Every one of :func:`_index_template_param_kinds`/:func:`_index_template_
    param_defaults`/:func:`_index_template_param_names` is a pure function of
    *root* alone -- it reads ``kind``/``name``/``inner``/``previousDecl`` and
    each ``ClassTemplateDecl``'s own parameter children, and nothing else. In
    particular none of them sees a binary's export table, the public-header
    selection, the target triple, or the C-vs-C++ language mode, so their
    results are identical for every member of a release fan-out that shares
    one header context, and for the neutral (export-evidence-free) parse of
    the same AST. That is what makes this bundle safe to build once per raw
    AST and hand to every parser over it (``dumper_clang._ClangAstParser``'s
    own ``_template_param_indexes_for``), instead of paying three whole-AST
    walks -- four, really: ``_index_template_param_defaults`` runs
    ``_index_template_param_names`` internally as well -- per constructed
    parser.

    Deliberately NOT the three ``dict[str, list[...]]`` objects the builders
    return. A value shared across parsers must not be mutable through any
    consumer's own supported interface, and a ``frozen=True`` dataclass alone
    would not give that: it freezes the three *attribute bindings* and leaves
    the dicts and their nested lists fully writable, so one member's parser
    could still corrupt what every other member reads. :func:`build_template_
    param_indexes` therefore rebuilds each index as a ``MappingProxyType``
    over ``str -> tuple[str | None, ...]``: the mapping rejects item
    assignment/deletion, each row is a tuple, and a row's own elements are
    ``str``/``None``, which are immutable outright. So the whole structure is
    read-only to its depth, not just at its surface -- and it costs one
    shallow rebuild per AST rather than a per-parser ``deepcopy``, which
    would put back exactly the per-parser work this exists to remove.

    The builders themselves keep returning plain mutable dicts, unchanged:
    they are a long-standing helper contract with direct callers and tests of
    their own (``extract.headers.clang.vtable`` re-exports all three), and this is a
    narrow immutable view added *for the new shared consumer*, not a
    migration of that contract.
    """

    kinds: TemplateParamIndex
    defaults: TemplateParamIndex
    names: TemplateParamIndex
    # The spelled defaults of ADR-085 D1's fact, for every class template whose
    # defaults are all spelled (a non-type or template-template default is
    # spelled too). A template with an unspelled default has no row.
    fact_defaults: TemplateParamIndex


def namespace_constraint_declarations(
    root: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str | None]]:
    """Identify namespace declarations and Clang spellings of enum types."""
    names = {}
    enums: dict[str, str | None] = {}
    pending: list[tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]] = [
        (root, (), ())
    ]
    while pending:
        node, scope, elided = pending.pop()
        kind = node.get("kind")
        if kind in (
            "VarTemplateDecl",
            "RecordDecl",
            "CXXRecordDecl",
            "EnumConstantDecl",
        ) or (kind == "FunctionTemplateDecl" and _is_constexpr_predicate(node)):
            name, key = node.get("name"), node.get("id")
            if isinstance(name, str) and name and isinstance(key, str):
                names[key] = "::".join((*scope, name))
            continue
        if kind in ("NamespaceDecl", "EnumDecl"):
            name = node.get("name")
            if not isinstance(name, str) or not name:
                continue
            scope = (*scope, name)
            if kind != "NamespaceDecl" or not node.get("isInline"):
                elided = (*elided, name)
            if kind == "EnumDecl":
                canonical = "::".join(scope)
                for spelling in {canonical, "::".join(elided)}:
                    if enums.setdefault(spelling, canonical) != canonical:
                        enums[spelling] = None
        elif kind not in ("TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"):
            continue
        pending.extend(
            (child, scope, elided)
            for child in ast_inner(node)
            if isinstance(child, dict)
        )
    return names, enums


def _is_constexpr_predicate(node: dict[str, Any]) -> bool:
    return any(
        child.get("kind") == "FunctionDecl"
        and child.get("constexpr") is True
        and (child.get("type") or {}).get("qualType") in ("bool ()", "bool () noexcept")
        for child in ast_inner(node)
    )


def enum_parameter_types(
    template: str, node: dict[str, Any], enums: Mapping[str, str | None]
) -> list[str | None]:
    """Index enum names and references to earlier direct type parameters.

    A row entry like "#0" defers type resolution to the concrete argument at
    that position. The prefix cannot be part of a C++ qualified enum name.
    """
    types: list[str | None] = []
    parameters: set[str] = set()
    type_parameters: dict[str, int] = {}
    scope = template.rpartition("::")[0]
    for child in ast_inner(node):
        kind = child.get("kind")
        if kind == "NonTypeTemplateParmDecl":
            info = child.get("type") or {}
            spelling = info.get("desugaredQualType") or info.get("qualType")
            written = info.get("qualType")
            if (
                isinstance(written, str)
                and written in type_parameters
                and not child.get("isParameterPack")
            ):
                types.append(f"#{type_parameters[written]}")
            elif (
                not isinstance(spelling, str)
                or spelling.split("::", 1)[0] in parameters
            ):
                types.append(None)
            else:
                qualified = f"{scope}::{spelling}" if scope else spelling
                candidates = {
                    enums[key] for key in (spelling, qualified) if key in enums
                }
                if (
                    info.get("desugaredQualType")
                    and "::" in spelling
                    and spelling in enums
                ):
                    types.append(enums[spelling])
                else:
                    types.append(candidates.pop() if len(candidates) == 1 else None)
        elif kind in ("TemplateTypeParmDecl", "TemplateTemplateParmDecl"):
            if (
                kind == "TemplateTypeParmDecl"
                and not child.get("isParameterPack")
                and isinstance(name := child.get("name"), str)
            ):
                type_parameters[name] = len(types)
            types.append(None)
        else:
            break
        if isinstance(name := child.get("name"), str):
            parameters.add(name)
    return types


def _freeze_template_param_index(
    index: dict[str, list[str | None]],
) -> TemplateParamIndex:
    """*index* as a read-only mapping of read-only rows (see above)."""

    return MappingProxyType({key: tuple(row) for key, row in index.items()})


def _positional_row(
    row: Sequence[str | None], names: Sequence[str | None] | None
) -> list[str | None]:
    """*row* with each reference to the template's own parameter replaced by
    its position (``<param 0>``).

    ``template <class T, class U = T>`` and ``template <class A, class B = A>``
    are the same declaration; spelled raw, the defaults ``"T"`` and ``"A"``
    compare unequal and a pure rename reads as a default change.
    """
    own = {name: i for i, name in enumerate(names or ()) if name}
    if not own:
        return list(row)
    pattern = re.compile(r"(?<![\w:])(" + "|".join(map(re.escape, own)) + r")(?!\w)")
    return [
        None
        if spelled is None
        else pattern.sub(lambda m: f"<param {own[m.group(1)]}>", spelled)
        for spelled in row
    ]


def _index_template_param_default_facts(
    names: Mapping[str, Sequence[str | None]],
    decls: ClassTemplateDecls,
    source_span: Callable[[str, int, int], str | None],
) -> dict[str, list[str | None]]:
    """``qualified template name -> per-position spelled defaults`` for the
    ADR-085 D1 fact (see :func:`_template_param_default_spellings`), over the
    same dependent-translated registration as
    :func:`_index_template_param_defaults`, with each row made positional.

    A pattern with any default that is not spelled is absent (UNKNOWN). The
    registration is conservative as a whole: if any declaration of a name leaves
    a default unspelled, the name is dropped, never trusted from its spelled half.
    """
    unspelled: set[str] = set()

    def spellings_for(qualname: str, node: dict[str, Any]) -> list[str | None]:
        spelled = _template_param_default_spellings(node, source_span)
        if spelled is None:
            unspelled.add(qualname)
            return []
        return _translate_dependent_defaults(
            spelled, _template_param_names(node), names.get(qualname)
        )

    registered = _register_all(decls, spellings_for)
    return {
        qualname: _positional_row(row, names.get(qualname))
        for qualname, row in registered.items()
        if qualname not in unspelled
    }


def build_template_param_indexes(root: dict[str, Any]) -> TemplateParamIndexes:
    """Build all three template-parameter indexes of *root* in one call.

    A thin composition of the three existing builders, deliberately *not* a
    fused single registration pass: each one carries its own hard-won registration
    semantics (``_register_template_param_metadata``'s ``previousDecl``
    merge, and ``_index_template_param_defaults``'s dependent-default
    translation through the names index, which is why it consumes the names
    index rather than being folded into it), and merging the three walks is a
    separate optimization with separate risk. This one only changes *how
    often* they run, never what they answer.
    """

    # One whole-document traversal; each index replays its own registration
    # over the collected declarations (see `class_template_decls`).
    decls = class_template_decls(root)
    names = _index_template_param_names(root, decls)
    defaults = _index_template_param_defaults(root, names, decls)
    facts = _index_template_param_default_facts(names, decls, _source_span_reader())
    return TemplateParamIndexes(
        kinds=_freeze_template_param_index(_index_template_param_kinds(root, decls)),
        defaults=_freeze_template_param_index(defaults),
        names=_freeze_template_param_index(names),
        fact_defaults=_freeze_template_param_index(facts),
    )
