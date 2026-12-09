# Copyright 2026 Nikolay Petrov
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

"""Records for explicitly instantiated or specialized class templates.

``extern template class Buffer<int>;``, ``template class Buffer<int>;`` and
``template<> struct Buffer<int> {...}`` each put a complete
``ClassTemplateSpecializationDecl`` outside its ``ClassTemplateDecl`` (an
implicit instantiation's complete node lives only inside it, so it is
``in_template`` during the walk). Such a specialization has one fixed layout,
so the clang backend records it under its spelled ``Buffer<int>`` name, the
name castxml gives it, and the layout pass can then size it. A supported
partial specialization is a dependent pattern with fields and no fixed layout.

A specialization's members are scoped by ``dumper_clang._walk``'s
``ClassTemplateSpecializationDecl`` branch, which builds *spelling* with
``templates._specialization_spelling`` under the same template parameter
context its base lookup uses, so the record name and its members' owner agree.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from ....model import RecordType
from ....model.identity import ScopePath
from .ast_inner import ast_inner
from .constraints import FunctionConstraintIndex
from .context import _Decl, is_builtin_file
from .nested_partial_arguments import (
    bitint_aliases,
    qualify_nested_type_arguments,
    recover_partial_alias_arguments,
    resolve_partial_parameters,
    structural_parameter_type,
    written_partial_arguments,
)
from .scope import scope_segment_for
from .source_spans import source_span_reader
from .template_decl_walk import class_template_decls
from .template_param_indexes import TemplateParamIndexes, enum_parameter_types
from .templates import _SAFE_NONTYPE_INT_TYPES, _register_all, _specialization_spelling


class SpecializationContext:
    """Resolve a specialization's record and member scope together."""

    def __init__(
        self,
        root: dict[str, Any],
        indexes: TemplateParamIndexes,
        concrete_arguments: dict[int, str] | None = None,
    ) -> None:
        self._root = root
        self._read_partial_source = source_span_reader()
        self._indexes = indexes
        self._concrete_arguments = concrete_arguments or {}
        self._namespaces: dict[str, tuple[tuple[str, ...], ScopePath]] | None = None
        self._constraints: FunctionConstraintIndex | None = None
        self._constraint_declarations: tuple[dict[str, str], set[str]] | None = None
        self._enum_parameters: dict[str, list[str | None]] | None = None
        self._bitint_aliases: dict[str, set[str]] | None = None
        self._scalar_parameters: dict[str, tuple[str, int, int] | None] | None = None

    def constraint_index(self) -> FunctionConstraintIndex:
        if self._constraints is None:
            self._constraints = FunctionConstraintIndex(self._root)
        return self._constraints

    def _concept_name(self, node: dict[str, Any]) -> str:
        return self.constraint_index().concept_name(node)

    def _declarations(self) -> tuple[dict[str, str], set[str]]:
        if self._constraint_declarations is None:
            self._constraint_declarations = _namespace_constraint_declarations(
                self._root
            )
        return self._constraint_declarations

    def _declaration_name(self, decl_id: str) -> str | None:
        return self._declarations()[0].get(decl_id)

    def _enum_type(self, scope: tuple[str, ...], info: dict[str, Any]) -> str | None:
        _, enums = self._declarations()
        canonical = info.get("desugaredQualType")
        if isinstance(canonical, str):
            return canonical if canonical in enums else None
        # Newer Clang versions can leave a local enum name unqualified.
        written = "::".join((*scope, info.get("qualType", "")))
        return written if written in enums else None

    def _enum_parameter(
        self, template: str, index: int, arguments: Sequence[dict[str, Any]] = ()
    ) -> str | None:
        if self._enum_parameters is None:
            _, enums = self._declarations()
            self._enum_parameters = _register_all(
                class_template_decls(self._root),
                lambda qualified, node: enum_parameter_types(qualified, node, enums),
            )
        types = self._enum_parameters.get(template)
        spelling = types[index] if types is not None and index < len(types) else None
        if spelling is None or not spelling.startswith("#"):
            return spelling
        position = int(spelling[1:])
        if position >= len(arguments):
            return None
        argument_type = arguments[position].get("type") or {}
        canonical = argument_type.get("desugaredQualType") or argument_type.get(
            "qualType"
        )
        _, enums = self._declarations()
        return canonical if isinstance(canonical, str) and canonical in enums else None

    def _array_bound_parameter(self, decl_id: str) -> tuple[str, int, int] | None:
        if self._scalar_parameters is None:
            parameters: dict[str, tuple[str, int, int] | None] = {}
            pending = [self._root]
            while pending:
                node = pending.pop()
                pending.extend(
                    child for child in ast_inner(node) if isinstance(child, dict)
                )
                if node.get("kind") != "NonTypeTemplateParmDecl":
                    continue
                param = _scalar_partial_parameter(node)
                if param is not None:
                    key = node["id"]
                    parameters[key] = (
                        param if parameters.get(key, param) == param else None
                    )
            self._scalar_parameters = parameters
        return self._scalar_parameters.get(decl_id)

    def _bitint_alias_names(self, type_id: str) -> set[str]:
        if self._bitint_aliases is None:
            self._bitint_aliases = bitint_aliases(self._root)
        return self._bitint_aliases.get(type_id, set())

    def resolve(
        self,
        node: dict[str, Any],
        name: str,
        scope: tuple[str, ...],
        scope_path: ScopePath,
        lookup_scope: tuple[str, ...],
        file: str | None = None,
    ) -> tuple[tuple[str, ...], ScopePath, tuple[str, ...], str | None, bool]:
        parent = node.get("parentDeclContextId")
        scope_known = True
        if isinstance(parent, str):
            if self._namespaces is None:
                self._namespaces = _specialization_namespace_scopes(self._root)
            semantic = self._namespaces.get(parent)
            scope_known = semantic is not None
            if semantic is not None:
                scope, scope_path = semantic
                lookup_scope = scope

        template_name = "::".join((*lookup_scope, name))
        param_kinds = self._indexes.kinds.get(template_name)
        if node.get("kind") == "ClassTemplatePartialSpecializationDecl":
            spelling = (
                _partial_specialization_spelling(
                    node,
                    name,
                    param_kinds,
                    self._concept_name,
                    self._declaration_name,
                    self._array_bound_parameter,
                    lambda: (
                        written_partial_arguments(
                            node, name, file, self._read_partial_source
                        )
                        if file
                        else None
                    ),
                    lambda index: self._enum_parameter(template_name, index),
                    self._bitint_alias_names,
                    lambda info: self._enum_type(lookup_scope, info),
                    self._concrete_arguments.get,
                )
                if scope_known
                else None
            )
        else:
            arguments = [
                child
                for child in ast_inner(node)
                if isinstance(child, dict) and child.get("kind") == "TemplateArgument"
            ]
            spelling = _specialization_spelling(
                node,
                name,
                param_kinds,
                self._indexes.defaults.get(template_name),
                self._indexes.names.get(template_name),
                resolved_arguments=_typed_value_arguments(
                    arguments,
                    param_kinds,
                    lambda index: self._enum_parameter(template_name, index, arguments),
                ),
            )
        return scope, scope_path, lookup_scope, spelling, scope_known


def _specialization_namespace_scopes(
    root: dict[str, Any],
) -> dict[str, tuple[tuple[str, ...], ScopePath]]:
    """``NamespaceDecl`` id -> the (names, typed path) of the scope it opens.

    An anonymous namespace is left out: its typed segment needs the walk's
    per-parent ordinal, so a specialization declared into one keeps its
    lexical scope instead of a guessed one. Only namespace-level nodes are
    visited. The caller builds the index only when a declaration names its
    semantic parent explicitly.
    """
    index: dict[str, tuple[tuple[str, ...], ScopePath]] = {}
    stack: list[tuple[Any, tuple[str, ...], ScopePath]] = [(root, (), ())]
    while stack:
        node, names, path = stack.pop()
        if not isinstance(node, dict):
            continue
        child_names, child_path = names, path
        if node.get("kind") == "NamespaceDecl":
            name = node.get("name") or ""
            segment = scope_segment_for(node, access="public") if name else None
            if segment is None:
                continue  # anonymous: neither it nor anything in it is indexed
            child_names, child_path = (*names, name), (*path, segment)
            if isinstance(node.get("id"), str):
                index[node["id"]] = (child_names, child_path)
        elif node.get("kind") not in ("TranslationUnitDecl", "LinkageSpecDecl"):
            continue  # a namespace is only ever nested in these
        stack.extend((c, child_names, child_path) for c in ast_inner(node))
    return index


def is_explicit_specialization(node: dict[str, Any], *, in_template: bool) -> bool:
    """Whether *node* is a complete specialization declared outside its template."""
    return (
        not in_template
        # clang writes the key only on a definition; absent means "not one",
        # which only withholds the record (never asserts a fact).
        and node.get("completeDefinition") is True
        and not node.get("isImplicit")
    )


def _namespace_constraint_declarations(
    root: dict[str, Any],
) -> tuple[dict[str, str], set[str]]:
    names = {}
    enums = set()
    pending: list[tuple[dict[str, Any], tuple[str, ...]]] = [(root, ())]
    while pending:
        node, scope = pending.pop()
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
            if kind == "EnumDecl":
                enums.add("::".join(scope))
        elif kind not in ("TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"):
            continue
        pending.extend(
            (child, scope) for child in ast_inner(node) if isinstance(child, dict)
        )
    return names, enums


def _is_constexpr_predicate(node: dict[str, Any]) -> bool:
    return any(
        child.get("kind") == "FunctionDecl"
        and child.get("constexpr") is True
        and (child.get("type") or {}).get("qualType") in ("bool ()", "bool () noexcept")
        for child in ast_inner(node)
    )


def _forwarded_template_slots(
    arguments: list[dict[str, Any]],
    written: tuple[str, ...] | None,
    binders: dict[str, str],
) -> dict[int, str] | None:
    """Fill Clang's empty template arguments from the corresponding local binders."""
    if written is None or len(written) != len(arguments):
        return None
    slots = {}
    for index, (argument, phrase) in enumerate(zip(arguments, written, strict=True)):
        if (
            phrase in binders
            and not binders[phrase].endswith("...")
            and argument == {"kind": "TemplateArgument"}
        ):
            slots[index] = binders[phrase]
        elif _unspelled_template_pack(argument) and phrase.endswith("..."):
            binder = binders.get(phrase.removesuffix("...").rstrip())
            if not binder or not binder.endswith("..."):
                return None
            slots[index] = binder
        else:
            # Dependent type arguments may also mention the pack. Keep the
            # type printer's canonical parameter slots when it already
            # identifies every local binder mentioned in the written phrase.
            shown = (argument.get("type") or {}).get("qualType") or ""
            for word in re.findall(r"\b[A-Za-z_]\w*\b", phrase):
                if word in binders and not re.search(
                    rf"\b{re.escape(binders[word].removesuffix('...'))}\b", shown
                ):
                    return None
    return slots if set(slots.values()) == set(binders.values()) else None


def _unspelled_template_pack(argument: dict[str, Any]) -> bool:
    return argument.get("isPack") is True and ast_inner(argument) == [
        {"kind": "TemplateArgument"}
    ]


def _partial_specialization_spelling(
    node: dict[str, Any],
    name: str,
    param_kinds: Sequence[str | None] | None,
    concept_name: Callable[[dict[str, Any]], str],
    declaration_name: Callable[[str], str | None],
    array_bound_parameter: Callable[[str], tuple[str, int, int] | None],
    written_arguments: Callable[[], tuple[str, ...] | None] = lambda: None,
    enum_parameter: Callable[[int], str | None] = lambda _: None,
    bitint_alias_names: Callable[[str], set[str]] = lambda _: set(),
    enum_type: Callable[[dict[str, Any]], str | None] = lambda _: None,
    concrete_argument: Callable[[int], str | None] = lambda _: None,
) -> str | None:
    """Name a complete pattern with resolved arguments and type constraints."""
    if node.get("completeDefinition") is not True or node.get("isImplicit"):
        return None
    arguments: list[dict[str, Any]] = []
    bindings: dict[str, tuple[str, int, int]] = {}
    binding_names: dict[str, str] = {}
    type_parameters: dict[tuple[int, int], bool] = {}
    type_parameter_names: dict[str, tuple[int, int]] = {}
    template_binders: dict[str, str] = {}
    constraints: list[str] = []
    for child in ast_inner(node):
        kind = child.get("kind")
        if kind == "FullComment":
            continue
        if kind == "CXXRecordDecl" and child.get("isImplicit"):
            resolved = resolve_partial_parameters(
                arguments,
                param_kinds,
                bindings,
                array_bound_parameter,
                binding_names,
                written_arguments,
                bitint_alias_names,
                enum_parameter,
                enum_type,
            )
            if resolved is None:
                return None
            resolved.update(
                {
                    index: concrete
                    for index, argument in enumerate(arguments)
                    if (concrete := concrete_argument(id(argument))) is not None
                }
            )
            if template_binders:
                slots = _forwarded_template_slots(
                    arguments, written_arguments(), template_binders
                )
                if slots is None:
                    return None
                resolved.update(slots)
            for index, qualification in qualify_nested_type_arguments(
                arguments
            ).items():
                resolved.setdefault(index, qualification)
            resolved.update(
                _typed_value_arguments(arguments, param_kinds, enum_parameter)
            )
            resolved.update(
                recover_partial_alias_arguments(
                    arguments, written_arguments, type_parameter_names
                )
            )
            spelling = _specialization_spelling(
                {"inner": arguments},
                name,
                param_kinds,
                resolved_arguments=resolved,
            )
            if spelling is not None and constraints:
                return f"{spelling} requires {' && '.join(constraints)}"
            return spelling
        if kind == "TemplateArgument":
            if child.get("isPack"):
                elements = ast_inner(child)
                if _unspelled_template_pack(child) or (
                    len(elements) == 1
                    and elements[0].get("kind") == "TemplateArgument"
                    and elements[0].get("isExpr")
                ):
                    # Keep the value or template pack in its parameter slot.
                    arguments.append(child)
                elif any(
                    element.get("kind") != "TemplateArgument"
                    or element.get("isPack")
                    or not isinstance(element_type := element.get("type"), dict)
                    or not element_type.get("qualType")
                    for element in elements
                ):
                    return None
                else:
                    arguments.extend(elements)
            else:
                arguments.append(child)
            continue
        if kind == "NonTypeTemplateParmDecl":
            binding = _scalar_partial_parameter(
                child,
                allow_structural=True,
                allow_pack=True,
                is_enum_type=lambda info: enum_type(info) is not None,
            )
            if binding is None:
                return None
            bindings[child["id"]] = binding
            if isinstance(param_name := child.get("name"), str):
                binding_names[param_name] = child["id"]
            continue
        if kind == "TemplateTemplateParmDecl":
            # Retain an unconstrained template<class> binder or pack.
            parameters = ast_inner(child)
            binder, depth, position = (
                child.get("name"),
                child.get("depth"),
                child.get("index"),
            )
            if (
                not isinstance(binder, str)
                or type(depth) is not int
                or type(position) is not int
                or len(parameters) != 1
                or parameters[0].get("kind") != "TemplateTypeParmDecl"
                or parameters[0].get("isParameterPack")
                or ast_inner(parameters[0])
            ):
                return None
            suffix = "..." if child.get("isParameterPack") else ""
            template_binders[binder] = f"template-parameter-{depth}-{position}{suffix}"
            continue
        if kind in (
            "ConceptSpecializationExpr",
            "UnresolvedLookupExpr",
            "ParenExpr",
            "CallExpr",
        ):
            constraint = _associated_requirement(
                child, concept_name, declaration_name, type_parameters
            )
            if constraint is None:
                return None
            constraints.append(f"({constraint})")
            continue
        if kind != "TemplateTypeParmDecl":
            # A requires-clause or unsupported parameter can distinguish patterns.
            return None
        depth, position = child.get("depth"), child.get("index")
        if type(depth) is int and type(position) is int:
            type_parameters[depth, position] = bool(child.get("isParameterPack"))
            if isinstance(param_name := child.get("name"), str):
                type_parameter_names[param_name] = (depth, position)
        if ast_inner(child):
            constraint = _bound_type_constraint(child, concept_name)
            if constraint is None:
                return None
            constraints.append(constraint)
    return None


def _typed_value_arguments(
    arguments: Sequence[dict[str, Any]],
    param_kinds: Sequence[str | None] | None,
    enum_parameter: Callable[[int], str | None],
) -> dict[int, str]:
    resolved = {}
    for index, argument in enumerate(arguments):
        value = argument.get("value")
        if type(value) is not int:
            continue
        kind = param_kinds[index] if param_kinds and index < len(param_kinds) else None
        if kind is None:
            if enum_type := enum_parameter(index):
                resolved[index] = f"{enum_type}({value})"
        elif value == -1 and kind.startswith("unsigned "):
            # Clang serializes the unsigned maximum as signed -1. A typed
            # conversion preserves the value without guessing a target width.
            resolved[index] = f"static_cast<{kind}>(-1)"
    return resolved


def _associated_requirement(
    expression: dict[str, Any],
    concept_name: Callable[[dict[str, Any]], str],
    declaration_name: Callable[[str], str | None],
    parameters: dict[tuple[int, int], bool],
) -> str | None:
    while expression.get("kind") == "ParenExpr":
        children = ast_inner(expression)
        if len(children) != 1:
            return None
        expression = children[0]
    name: str | None
    kind = expression.get("kind")
    if kind == "ConceptSpecializationExpr":
        children = ast_inner(expression)
        if (
            not children
            or children[0].get("kind") != "ImplicitConceptSpecializationDecl"
        ):
            return None
        use = children[0]
        name = concept_name(use)
    elif kind == "CallExpr":
        call = ast_inner(expression)
        if len(call) != 1 or call[0].get("kind") != "UnresolvedLookupExpr":
            return None
        use = call[0]
        name = _nullary_predicate_name(use, declaration_name)
    elif kind == "UnresolvedLookupExpr":
        lookups = expression.get("lookups")
        if (
            expression.get("usesADL") is not False
            or not isinstance(lookups, list)
            or len(lookups) != 1
            or not isinstance(lookups[0], dict)
            or lookups[0].get("kind") != "VarTemplateDecl"
        ):
            return None
        use = expression
        name = declaration_name(lookups[0].get("id", ""))
    else:
        return None
    if not name or name == "?":
        return None
    arguments = []
    for argument in ast_inner(use):
        if argument.get("kind") == "FullComment":
            continue
        if argument.get("kind") != "TemplateArgument":
            return None
        elements = ast_inner(argument) if argument.get("isPack") else (argument,)
        for element in elements:
            if element.get("kind") != "TemplateArgument" or element.get("isPack"):
                return None
            nodes = ast_inner(element)
            if len(nodes) != 1:
                return None
            spelling = _associated_argument(nodes[0], parameters, declaration_name)
            if spelling is None:
                return None
            arguments.append(spelling)
    suffix = "()" if kind == "CallExpr" else ""
    return f"{name}<{', '.join(arguments)}>{suffix}"


def _nullary_predicate_name(
    lookup: dict[str, Any], declaration_name: Callable[[str], str | None]
) -> str | None:
    """Require a single qualified overload family for a call without ADL arguments."""
    lookups = lookup.get("lookups")
    if not isinstance(lookups, list) or not lookups:
        return None
    names = set()
    for entry in lookups:
        if not isinstance(entry, dict) or entry.get("kind") != "FunctionTemplateDecl":
            return None
        name = declaration_name(entry.get("id", ""))
        if name is None:
            return None
        names.add(name)
    return names.pop() if len(names) == 1 else None


def _associated_argument(
    node: dict[str, Any],
    parameters: dict[tuple[int, int], bool],
    declaration_name: Callable[[str], str | None],
) -> str | None:
    kind = node.get("kind")
    spelling = (node.get("type") or {}).get("qualType")
    if kind == "ConstantExpr":
        children = ast_inner(node)
        declaration = (
            children[0].get("referencedDecl") or {}
            if len(children) == 1 and children[0].get("kind") == "DeclRefExpr"
            else {}
        )
        value = node.get("value")
        if (
            declaration.get("kind") == "EnumConstantDecl"
            and isinstance(value, str)
            and re.fullmatch(r"-?[0-9]+", value)
        ):
            enumerator = declaration_name(declaration.get("id", ""))
            if enumerator and "::" in enumerator:
                return f"{enumerator.rpartition('::')[0]}({value})"
        return None
    if kind == "BuiltinType":
        return spelling if isinstance(spelling, str) and spelling else None
    if kind == "RecordType":
        return declaration_name((node.get("decl") or {}).get("id", ""))
    expansion = kind == "PackExpansionType"
    if expansion:
        children = ast_inner(node)
        if len(children) != 1:
            return None
        node = children[0]
    if node.get("kind") != "TemplateTypeParmType":
        return None
    depth, index = node.get("depth"), node.get("index")
    if (
        type(depth) is not int
        or type(index) is not int
        or parameters.get((depth, index)) is not expansion
    ):
        return None
    return f"type-parameter-{depth}-{index}" + ("..." if expansion else "")


def _bound_type_constraint(
    parameter: dict[str, Any], concept_name: Callable[[dict[str, Any]], str]
) -> str | None:
    """Resolve a concept applied to this parameter and optional builtin types."""
    nodes = ast_inner(parameter)
    depth, index = parameter.get("depth"), parameter.get("index")
    if (
        parameter.get("isParameterPack")
        or not isinstance(parameter.get("id"), str)
        or type(depth) is not int
        or type(index) is not int
        or len(nodes) != 1
        or nodes[0].get("kind") != "ConceptSpecializationExpr"
    ):
        return None
    expression = ast_inner(nodes[0])
    if (
        not expression
        or expression[0].get("kind") != "ImplicitConceptSpecializationDecl"
    ):
        return None
    canonical = [
        child
        for child in ast_inner(expression[0])
        if child.get("kind") != "FullComment"
    ]
    argument = f"type-parameter-{depth}-{index}"
    if not canonical or canonical[0].get("kind") != "TemplateArgument":
        return None
    types = ast_inner(canonical[0])
    if len(types) != 1 or types[0].get("kind") != "TemplateTypeParmType":
        return None
    target = types[0]
    if (target.get("depth"), target.get("index")) != (depth, index):
        return None
    # Clang 19 writes the canonical type, while 22 can retain the declaration.
    if (target.get("type") or {}).get("qualType") != argument and (
        target.get("decl") or {}
    ).get("id") != parameter.get("id"):
        return None
    name = concept_name(expression[0])
    extra = _concept_builtin_arguments(canonical[1:])
    if name == "?" or extra is None:
        return None
    return f"{name}<{', '.join((argument, *extra))}>"


def _concept_builtin_arguments(arguments: Sequence[dict[str, Any]]) -> list[str] | None:
    """Spell only concrete builtin arguments, including a flat type pack."""
    spellings = []
    for argument in arguments:
        if argument.get("kind") != "TemplateArgument":
            return None
        elements = ast_inner(argument) if argument.get("isPack") else (argument,)
        for element in elements:
            if (
                not isinstance(element, dict)
                or element.get("kind") != "TemplateArgument"
            ):
                return None
            types = ast_inner(element)
            if len(types) != 1 or types[0].get("kind") != "BuiltinType":
                return None
            spelling = (types[0].get("type") or {}).get("qualType")
            if not isinstance(spelling, str) or not spelling:
                return None
            spellings.append(spelling)
    return spellings


def _scalar_partial_parameter(
    node: dict[str, Any],
    *,
    allow_structural: bool = False,
    allow_pack: bool = False,
    is_enum_type: Callable[[dict[str, Any]], bool] = lambda _: False,
) -> tuple[str, int, int] | None:
    info = node.get("type") or {}
    spelling = info.get("desugaredQualType") or info.get("qualType")
    depth, index = node.get("depth"), node.get("index")
    if (
        not isinstance(node.get("id"), str)
        or (node.get("isParameterPack") and not allow_pack)
        or ast_inner(node)
        or type(depth) is not int
        or type(index) is not int
    ):
        return None
    if isinstance(spelling, str) and (
        spelling in ("bool", "auto")
        or spelling in _SAFE_NONTYPE_INT_TYPES
        or is_enum_type(info)
    ):
        return spelling + ("..." if node.get("isParameterPack") else ""), depth, index
    if allow_structural and (structural := structural_parameter_type(node)):
        return structural, depth, index
    return None


def collect_specialization_record(
    out: list[tuple[_Decl, str]],
    node: dict[str, Any],
    spelling: str,
    in_template: bool,
    decl_args: tuple[Any, ...],
) -> None:
    """Append a supported specialization with the resolved semantic scope."""
    partial = node.get("kind") == "ClassTemplatePartialSpecializationDecl"
    if not partial and not is_explicit_specialization(node, in_template=in_template):
        return
    scope, file, access, extern_c, in_friend, scope_path = decl_args
    entry = _Decl(
        node,
        scope,
        file,
        access,
        extern_c=extern_c,
        in_friend=in_friend,
        in_template=partial,
        scope_path=scope_path,
    )
    out.append((entry, spelling))


def explicit_specialization_records(
    entries: list[tuple[_Decl, str]],
    taken: set[str],
    build_record: Callable[..., RecordType],
) -> list[RecordType]:
    """One record per spelling; the first complete node wins, never shadowing
    an ordinary record already named *taken*."""
    out: list[RecordType] = []
    seen = set(taken)
    for entry, spelling in entries:
        identity = "::".join((*entry.scope, spelling)) if entry.scope else spelling
        if identity in seen or is_builtin_file(entry.file):
            continue
        seen.add(identity)
        out.append(build_record(entry, override_name=spelling))
    return out
