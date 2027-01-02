# SPDX-License-Identifier: Apache-2.0
"""Collect the source-only names of ``model/source_name_table`` from a Clang AST.

Both header backends use it: the clang backend over its own AST, castxml over
the AST its clang join parsed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ....model import source_name_table as keys
from ....model.source_name_table import CONSTRUCTOR, Member
from .ast_inner import ast_inner
from .canonical_slots import SLOT_KINDS, Slot, canonical_type_rows
from .class_name_rows import ClassNames, class_name_rows, friend_class_rows
from .concept_constraints import _type_param_names, _without_auto_constraints
from .context import (
    has_explicit_asm_label,
    is_builtin_file,
    node_file,
    undecorated_symbol,
)
from .declared_values import client_compiles, constant_evaluation, constant_value
from .expr import _initializer_value
from .instance_members import enumerators, instance_members
from .module_exports import module_export_rows
from .return_type import return_type
from .skipped_subtree import file_after_children
from .source_scopes import scope_entries
from .special_members import handed_out_classes, own_constructors, special_members
from .template_default_entries import positional_spelling
from .template_head_rows import TemplateRows
from .template_instances import TemplateInstances
from .template_layout import TemplateLayouts
from .template_rows import (
    CLASS_SPECIALIZATIONS,
    add_function_head,
    merge_parameters,
    parameter_kinds,
    public_member_names,
    template_body,
    written_specialization,
)
from .template_shape import aggregate_facts, template_head
from .type_attributes import (
    MODELLED_ATTRIBUTES,
    function_attributes,
    is_nodiscard,
    typedef_attributes,
)
from .written_parameters import parameter_list as _parameters
from .written_types import resolved_text

__all__ = ["NO_SOURCE_NAMES", "SourceNameEntry", "source_name_entries"]

#: ``(row key, value, declaring header)``.
SourceNameEntry = tuple[str, str, str]

_METHODS = {"CXXMethodDecl", "CXXConversionDecl"}
_FUNCTIONS = {"FunctionDecl", "CXXConstructorDecl", *_METHODS}
_RECORDS = {"CXXRecordDecl"}
_VARIABLE_SPECIALIZATIONS = {
    "VarTemplatePartialSpecializationDecl",
    "VarTemplateSpecializationDecl",
}
_TRANSPARENT = {"LinkageSpecDecl", "ExportDecl", "TranslationUnitDecl"}
_TYPES = {
    "CXXRecordDecl",
    "ClassTemplateDecl",
    "EnumDecl",
    "TypedefDecl",
    "TypeAliasDecl",
    "TypeAliasTemplateDecl",
}
#: The rows of headers that spell none of these constructs.
NO_SOURCE_NAMES: list[SourceNameEntry] = [
    (keys.TEMPLATES_MODELLED, keys.HEADS_MODELLED, ""),
    (keys.EVALUATION_MODELLED, "", ""),
    (keys.SCOPE_NAMES_MODELLED, "", ""),
    (keys.SPECIALIZATIONS_MODELLED, "", ""),
    (
        keys.SCOPES_MODELLED,
        ",".join(sorted(MODELLED_ATTRIBUTES)),
        "",
    ),
]

_NAMESPACES = frozenset({"NamespaceDecl", "NamespaceAliasDecl", "UsingDirectiveDecl"})
_TEMPLATES = frozenset(
    {"ClassTemplateDecl", "FunctionTemplateDecl", "TypeAliasTemplateDecl"}
)
_PATTERNS = _FUNCTIONS | _RECORDS | {"TypeAliasDecl"}
_VALUES = frozenset({"FieldDecl", "VarDecl", "EnumConstantDecl"})


def _type_text(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


def _base_name(spelled: str) -> str:
    """A base type's name without its template arguments."""
    return spelled.partition("<")[0].removeprefix("typename ").strip().lstrip(":")


def _function_name(node: dict[str, Any]) -> str:
    if node.get("kind") == "CXXConstructorDecl":
        return CONSTRUCTOR
    return str(node.get("name") or "")


class _Collector:
    def __init__(self, root: dict[str, Any]) -> None:
        self.entries: list[SourceNameEntry] = []
        self._classes: dict[str, ClassNames] = {}
        #: declaration id -> ``(kind, owner, name, parameters, symbol, access)``.
        self._ids: dict[str, Member] = {}
        self._namespaces: dict[str, str] = {}
        self._functions: dict[str, tuple[list[Any], str]] = {}
        self._evaluated: dict[str, tuple[list[Any], str]] = {}
        #: Function template with its signature -> its contract attributes.
        self._attributes: dict[str, tuple[frozenset[str], str]] = {}
        self._heads: dict[str, tuple[dict[str, list[list[list[str]]]], str]] = {}
        #: Function template declarations -> ``(scope, access)``.
        self._declared: dict[str, tuple[tuple[str, ...], str]] = {}
        self._variables: dict[str, tuple[dict[str, str], str]] = {}
        self._specializations: dict[str, tuple[dict[str, str], str]] = {}
        self._members: dict[str, tuple[dict[str, list[str]], str]] = {}
        self._bodies: dict[str, tuple[dict[str, str], str]] = {}
        self._parameters: dict[str, tuple[list[str], str]] = {}
        self._special: dict[str, dict[str, str]] = {}
        #: Class template instances, whose members have declarations of their own.
        self._instance_nodes: list[tuple[str, dict[str, Any]]] = []
        self._usings: list[tuple[str, dict[str, Any], str, str]] = []
        self._templates = TemplateRows(self._add)
        self.slots: list[Slot] = []
        #: The names of members of a template and of function templates.
        self.pattern_names: set[str] = set()
        self._layouts = TemplateLayouts()
        self._instances = TemplateInstances()
        self.entries.extend(NO_SOURCE_NAMES)
        #: ``(class, befriended class as spelled or declared, file)``.
        self._friends: list[tuple[str, str, str]] = []
        self._walk(root, (), "", "public", "namespace", ())
        self._resolve_usings()
        for row in class_name_rows(self._classes):
            self._add(*row)
        for row in friend_class_rows(self._friends, self._ids.values(), self._classes):
            self._add(*row)
        self._templates.flush()
        del self._templates  # It calls back into this object: a cycle.
        for name, (types, file) in self._functions.items():
            self._add(keys.TEMPLATE_FUNCTION + name, json.dumps(sorted(types)), file)
        for name, (tokens, file) in self._attributes.items():
            self._add(keys.TEMPLATE_ATTRIBUTES + name, ",".join(sorted(tokens)), file)
        for name, (evaluated, file) in self._evaluated.items():
            self._add(
                keys.TEMPLATE_EVALUATION + name, json.dumps(sorted(evaluated)), file
            )
        for name, (parameters, file) in self._parameters.items():
            self._add(keys.TEMPLATE_PARAMETERS + name, json.dumps(parameters), file)
        for name, (names, file) in self._members.items():
            value = json.dumps(names, sort_keys=True)
            self._add(keys.TEMPLATE_MEMBERS + name, value, file)
        for row in (*self._layouts.rows(), *self._instances.rows()):
            self._add(*row)
        for family, tables in (
            (keys.TEMPLATE_VARIABLE, self._variables),
            (keys.TEMPLATE_SPECIALIZATIONS, self._specializations),
            (keys.TEMPLATE_BODIES, self._bodies),
        ):
            for name, (values, file) in tables.items():
                self._add(family + name, json.dumps(values, sort_keys=True), file)
        for name, (heads, file) in self._heads.items():
            ordered = {parameters: sorted(rows) for parameters, rows in heads.items()}
            self._add(
                keys.TEMPLATE_HEAD + name, json.dumps(ordered, sort_keys=True), file
            )

    def _add(self, key: str, value: str, file: str) -> None:
        if file and not is_builtin_file(file):
            self.entries.append((key, value, file))

    # -- traversal; *mode* says what a node's children may record.
    def _walk(
        self,
        node: Any,
        scope: tuple[str, ...],
        file: str,
        access: str,
        mode: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> str:
        if not isinstance(node, dict):
            return file
        file = node_file(node, file)
        kind = str(node.get("kind"))
        name = str(node.get("name") or "")
        children = ast_inner(node)
        child_scope, child_mode, child_levels = scope, "off", levels
        if mode == "namespace":
            self._layouts.declare(node, scope, file)
            self._instances.declare(node, "::".join((*scope, name)), file)
        if mode != "off" and access == "public" or mode == "record":
            child_scope, child_mode, child_levels = self._declaration(
                node, kind, name, children, scope, file, access, mode, levels
            )
        if child_mode == "off":  # nothing below records: only the file moves on
            return file_after_children(node, file, node_file)
        running = access
        if kind in _RECORDS and child_mode == "record":
            running = "private" if node.get("tagUsed") == "class" else "public"
        elif child_mode == "namespace":
            running = "public"
        for child in children:
            if isinstance(child, dict) and child.get("kind") == "AccessSpecDecl":
                running = str(child.get("access") or running)
            file = self._walk(
                child, child_scope, file, running, child_mode, child_levels
            )
        return file

    def _declaration(
        self,
        node: dict[str, Any],
        kind: str,
        name: str,
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
        access: str,
        mode: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> tuple[tuple[str, ...], str, tuple[tuple[str, ...], ...]]:
        """Record *node*; return what its children are walked with."""
        off = (scope, "off", levels)
        if kind in _TRANSPARENT:
            return scope, mode, levels
        owner = "::".join(scope)
        qualified = "::".join((*scope, name))
        if kind in SLOT_KINDS and not levels:
            self.slots.append(Slot(node, owner, access, file))
        elif levels and kind in SLOT_KINDS:
            self.pattern_names.add(name)
        if kind in _NAMESPACES:
            return self._namespace_row(node, kind, name, scope, file, levels)
        if kind == "VarTemplateDecl":
            if access == "public":
                self._templates.head("variable", qualified, children, levels, file)
            return off
        if kind in _VARIABLE_SPECIALIZATIONS:
            self._variable_specialization(node, children, qualified, file, levels)
            return off
        if kind in CLASS_SPECIALIZATIONS:
            self._instance_nodes.append((qualified, node))
            if (written := written_specialization(node, levels, file)) is not None:
                table, _ = self._specializations.setdefault(qualified, ({}, file))
                table[written[0]] = written[1]
                self._member_names(qualified, written[0], node, file)
                self._layouts.template(qualified, written[0], node, levels, file)
                self._templates.specialization(node, scope, file, levels)
            return off
        if kind in {"UsingShadowDecl", "ConstructorUsingShadowDecl"}:
            self._usings.append((owner, node, file, access))
            return off
        if kind in _TEMPLATES:
            self._template(
                node, kind, name, children, scope, file, access, mode, levels
            )
            return off
        if kind in _RECORDS:
            if not self._class_declaration(node, name, scope, file, access, levels):
                return off
            if levels:  # a class nested in a class template
                self._templates.shape(node, qualified, file, levels)
            return (*scope, name), "record", levels
        if kind in _FUNCTIONS:
            self._function(node, scope, file, access, mode, levels, node)
            return off
        if kind == "CXXDestructorDecl" and access == "public" and not levels:
            self._client_body(node, undecorated_symbol(node) or "", mode, file)
            return off
        if kind == "FriendDecl":
            befriended = node.get("type") or {}
            spelled = befriended.get("desugaredQualType") or befriended.get("qualType")
            parameter = any(spelled in names for names in levels)
            if spelled and mode == "record" and not parameter:
                self._friends.append((owner, str(spelled), file))
            self._friend_templates(children, scope, file, levels)
            return off
        if kind in _TYPES:
            self._remember(node, "type", owner, name, "", access)
            if kind == "EnumDecl" and mode == "record":
                self._ids.update(enumerators(node, owner, access))
            self._nodiscard(node, qualified, file, access)
            if access == "public" and not levels:
                if stated := typedef_attributes(node):
                    self._add(keys.TYPEDEF_ATTRIBUTES + qualified, stated, file)
            if levels and mode == "record":
                self._alias(node, qualified, file, access, levels)
        elif kind in _VALUES and name:
            if levels and mode == "record":
                self._instances.pattern(node, node, qualified, file)
            self._remember(node, "variable", owner, name, "", access)
            if kind == "VarDecl":
                if access == "public" and not levels:
                    if (value := constant_value(node)) is not None:
                        self._add(keys.CONSTANT_VARIABLE + qualified, value, file)
                self._variable(node, children, (*scope, name), file, mode, levels)
        return off

    def _variable(
        self,
        node: dict[str, Any],
        children: list[Any],
        path: tuple[str, ...],
        file: str,
        mode: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        if node.get("storageClass") == "extern":
            self._thread_local(node, children, file)
        elif mode == "namespace" and not levels:
            self._closure(children, path, file)

    def _namespace_row(
        self,
        node: dict[str, Any],
        kind: str,
        name: str,
        scope: tuple[str, ...],
        file: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> tuple[tuple[str, ...], str, tuple[tuple[str, ...], ...]]:
        """A namespace, an alias of one, or a using-directive."""
        qualified = "::".join((*scope, name))
        if kind == "NamespaceDecl":
            if not name:
                return scope, "off", levels
            self._namespaces[str(node.get("id"))] = qualified
            if node.get("isInline"):
                self._add(keys.INLINE_NAMESPACE + qualified, "", file)
            return (*scope, name), "namespace", levels
        if kind == "NamespaceAliasDecl":
            target = self._namespace(node.get("aliasedNamespace") or {})
            self._add(keys.NAMESPACE_ALIAS + qualified, target, file)
        else:
            target = self._namespace(node.get("nominatedNamespace") or {})
            if target and not node.get("isImplicit"):
                owner = "::".join(scope) or "::"
                self._add(f"{keys.USING_DIRECTIVE}{owner} {target}", "", file)
        return scope, "off", levels

    def _template(
        self,
        node: dict[str, Any],
        kind: str,
        name: str,
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
        access: str,
        mode: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        """A class, function or alias template's written pattern."""
        inner = (_type_param_names(children), *levels)
        head = template_head(children, inner)
        if kind != "FunctionTemplateDecl" and access == "public":
            self._template_parameters(
                "::".join((*scope, name)), parameter_kinds(children, inner), file
            )
        pattern = next(
            (c for c in children if isinstance(c, dict) and c.get("kind") in _PATTERNS),
            None,
        )
        if pattern is None:
            return
        if kind == "FunctionTemplateDecl":
            declared = self._declared.get(
                str(node.get("previousDecl")), (scope, access)
            )
            self._declared[str(node.get("id"))] = declared
            if declared[0] != scope:
                # The definition of a member, outside its class. Its own row is
                # the declaration's, which spells the parameters of the class.
                self._body(pattern, declared, file, inner)
                return
            self._function(pattern, scope, file, access, mode, inner, node, head=head)
            return
        qualified = "::".join((*scope, name))
        self._remember(node, "type", "::".join(scope), name, "", access)
        if access == "public":
            family = "class" if kind == "ClassTemplateDecl" else "alias"
            self._templates.head(family, qualified, children, levels, file)
        if kind == "ClassTemplateDecl":
            self._instance_nodes += [
                (qualified, child)
                for child in children
                if child.get("kind") == "ClassTemplateSpecializationDecl"
            ]
            self._instances.owner(node, qualified, file)
            self._nodiscard(pattern, qualified, file, access)
            self._record(pattern, qualified, file)
            self._class_template(pattern, qualified, scope, name, file, access, inner)
            if access == "public" and pattern.get("completeDefinition"):
                self._layouts.template(qualified, "", node, levels, file)
                scalars = {n: {"default": "implicit"} for names in inner for n in names}
                offered = special_members(pattern, {**self._special, **scalars})
                self._special[qualified] = offered
                value = json.dumps(offered, sort_keys=True)
                self._add(keys.TEMPLATE_SPECIAL_MEMBERS + qualified, value, file)
        else:
            self._alias(pattern, qualified, file, access, inner)

    def _nodiscard(
        self, node: dict[str, Any], qualified: str, file: str, access: str
    ) -> None:
        if access == "public" and is_nodiscard(node):
            self._add(keys.NODISCARD_TYPE + qualified, "", file)

    def _template_parameters(
        self, qualified: str, parameters: list[str], file: str
    ) -> None:
        seen, first = self._parameters.get(qualified, (parameters, file))
        self._parameters[qualified] = (merge_parameters(seen, parameters), first)

    def _class_declaration(
        self,
        node: dict[str, Any],
        name: str,
        scope: tuple[str, ...],
        file: str,
        access: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> bool:
        """Record a class; whether its members are walked."""
        if not name:
            return False
        self._remember(node, "type", "::".join(scope), name, "", access)
        self._nodiscard(node, "::".join((*scope, name)), file, access)
        if not node.get("completeDefinition") or access != "public":
            return False
        qualified = "::".join((*scope, name))
        self._record(node, qualified, file)
        if not levels:
            offered = special_members(node, self._special)
            self._special[qualified] = offered
            value = json.dumps(offered, sort_keys=True)
            self._add(keys.SPECIAL_MEMBERS + qualified, value, file)
            for member in handed_out_classes(node):
                offered = special_members(member, self._special)
                self._add(
                    f"{keys.HANDED_OUT_MEMBERS}{qualified}::{member['name']}",
                    json.dumps(offered, sort_keys=True),
                    file,
                )
            constructors = own_constructors(node)
            self._add(keys.OWN_CONSTRUCTORS + qualified, constructors, file)
        self._aggregate(node, qualified, file)
        return True

    def _aggregate(self, node: dict[str, Any], qualified: str, file: str) -> None:
        if (aggregate := aggregate_facts(node)) is not None:
            self._add(keys.AGGREGATE + qualified, json.dumps(aggregate), file)

    def _namespace(self, reference: dict[str, Any]) -> str:
        return self._namespaces.get(
            str(reference.get("id")), str(reference.get("name") or "")
        )

    def _record(self, node: dict[str, Any], qualified: str, file: str) -> None:
        if not node.get("completeDefinition"):
            return
        self._classes[qualified] = ClassNames(
            file,
            [
                (_base_name(_type_text(base)), str(base.get("access") or ""))
                for base in node.get("bases") or ()
                if isinstance(base, dict)
            ],
        )

    def _class_template(
        self,
        pattern: dict[str, Any],
        qualified: str,
        scope: tuple[str, ...],
        name: str,
        file: str,
        access: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        if access != "public" or not pattern.get("completeDefinition"):
            return
        running = "private" if pattern.get("tagUsed") == "class" else "public"
        here = file
        for child in ast_inner(pattern):
            if not isinstance(child, dict):
                continue
            if child.get("kind") == "AccessSpecDecl":
                running = str(child.get("access") or running)
            here = self._walk(child, (*scope, name), here, running, "record", levels)
        self._templates.shape(pattern, qualified, file, levels)
        self._aggregate(pattern, qualified, file)
        self._add(keys.OWN_CONSTRUCTORS + qualified, own_constructors(pattern), file)
        self._member_names(qualified, "", pattern, file)

    def _member_names(
        self, qualified: str, arguments: str, node: dict[str, Any], file: str
    ) -> None:
        names, _ = self._members.setdefault(qualified, ({}, file))
        names[arguments] = public_member_names(node)

    def _remember(
        self,
        node: dict[str, Any],
        kind: str,
        owner: str,
        name: str,
        params: str,
        access: str,
    ) -> None:
        if not name or node.get("isImplicit"):
            return
        symbol = str(node.get("mangledName") or "") if kind == "function" else ""
        self._ids[str(node.get("id"))] = (kind, owner, name, params, symbol, access)
        if (record := self._classes.get(owner)) is not None:
            record.members[name].append((kind, params, symbol, access))

    def _body(
        self,
        node: dict[str, Any],
        declared: tuple[tuple[str, ...], str],
        file: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        """The fingerprint of a public templated function's body, if it has one."""
        scope, access = declared
        body = template_body(node, levels, file) if access == "public" else None
        if body is not None:
            qualified = "::".join((*scope, _function_name(node)))
            parameters, suffix = _parameters(node, levels)
            bodies, _ = self._bodies.setdefault(qualified, ({}, file))
            bodies[f"({', '.join(parameters)}){suffix}"] = body

    def _function(
        self,
        node: dict[str, Any],
        scope: tuple[str, ...],
        file: str,
        access: str,
        mode: str,
        levels: tuple[tuple[str, ...], ...],
        declaration: dict[str, Any],
        *,
        head: list[dict[str, Any]] | None = None,
    ) -> None:
        if node.get("isImplicit"):
            return
        owner = "::".join(scope)
        name = _function_name(node)
        constructor = name == CONSTRUCTOR
        if not name:
            return
        parameters, suffix = _parameters(node, levels)
        params = f"({', '.join(parameters)}){suffix}"
        self._remember(
            {**declaration, "mangledName": undecorated_symbol(node)},
            "function",
            owner,
            name,
            params,
            access,
        )
        if access != "public":
            return
        qualified = "::".join((*scope, name))
        if node.get("explicitlyDeleted") is True:
            # An out-of-line declaration can be visited at translation-unit
            # scope, where the lexical path has no class component.
            special = constructor and (
                not parameters
                or (
                    bool(scope)
                    and len(parameters) == 1
                    and parameters[0].endswith("&")
                    and scope[-1] in parameters[0]
                )
            )
            if not special and name != "operator=":
                symbol = undecorated_symbol(node)
                self._add(
                    f"{keys.DELETED}{qualified}{params}", f"{qualified}\n{symbol}", file
                )
            return
        symbol = undecorated_symbol(node)
        tokens = function_attributes(node)
        if symbol and not levels and not has_explicit_asm_label(node):
            if tokens:
                self._add(keys.ATTRIBUTES + symbol, ",".join(sorted(tokens)), file)
            self._client_body(node, symbol, mode, file)
            if node.get("immediate"):
                named = f"{owner}({', '.join(parameters)})" if constructor else ""
                self._add(keys.CONSTEVAL + symbol, named, file)
        if head is not None:
            known, _ = self._attributes.get(f"{qualified}{params}", (frozenset(), file))
            self._attributes[f"{qualified}{params}"] = (known | tokens, file)
        if levels and (head is not None or mode == "record"):
            spelled = _without_auto_constraints(_type_text(node))
            result = "" if constructor else return_type(spelled)
            defaulted = [
                c.get("init") is not None
                for c in ast_inner(node)
                if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
            ]
            row = [
                positional_spelling(result, levels),
                [
                    parameter + ("=" if default else "")
                    for parameter, default in zip(parameters, defaulted, strict=True)
                ],
                suffix.strip(),
            ]
            self._instances.pattern(node, declaration, qualified, file)
            rows, _ = self._functions.setdefault(qualified, ([], file))
            if row not in rows:
                rows.append(row)
            if head is not None:
                self._templates.function(node, qualified, row, head, file)
            if specifier := constant_evaluation(node):
                marked, _ = self._evaluated.setdefault(qualified, ([], file))
                evaluated = [parameters, suffix.strip(), specifier]
                if evaluated not in marked:
                    marked.append(evaluated)
            heads, _ = self._heads.setdefault(qualified, ({}, file))
            add_function_head(heads.setdefault(params, []), declaration, node, levels)
            self._body(node, (scope, access), file, levels)

    def _client_body(
        self, node: dict[str, Any], symbol: str, mode: str, file: str
    ) -> None:
        if node.get("isImplicit") or not symbol.startswith("_Z"):
            return
        if client_compiles(node, in_class=mode == "record"):
            self._add(keys.CLIENT_BODY + symbol, "", file)

    def _alias(
        self,
        node: dict[str, Any],
        qualified: str,
        file: str,
        access: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        if access == "public" and node.get("kind") != "EnumDecl":
            named = resolved_text(node.get("type") or {}, node)
            spelled = positional_spelling(named, levels)
            self._add(keys.TEMPLATE_ALIAS + qualified, spelled, file)

    def _variable_specialization(
        self,
        node: dict[str, Any],
        children: list[Any],
        qualified: str,
        file: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        """Clang nests implicit instantiations under the template, where
        :meth:`_declaration` does not descend; these are the written ones."""
        arguments = ", ".join(
            positional_spelling(resolved_text(c.get("type") or {}), levels)
            or str(c.get("value", "?"))
            for c in children
            if isinstance(c, dict) and c.get("kind") == "TemplateArgument"
        )
        value = _initializer_value(node)
        spelled = f"{positional_spelling(_type_text(node), levels)} = {value}"
        values, _ = self._variables.setdefault(qualified, ({}, file))
        values[arguments] = spelled

    def _closure(self, children: list[Any], scope: tuple[str, ...], file: str) -> None:
        """The call operator of a variable initialized with a lambda.

        The closure type has no name, so no record carries what the variable
        can be called with.
        """
        closure = next(
            (
                child
                for initializer in children
                if isinstance(initializer, dict)
                and initializer.get("kind") == "LambdaExpr"
                for child in ast_inner(initializer)
                if isinstance(child, dict) and child.get("kind") == "CXXRecordDecl"
            ),
            None,
        )
        for member in ast_inner(closure or {}):
            if not isinstance(member, dict):
                continue
            levels: tuple[tuple[str, ...], ...] = ((),)
            method = member
            if member.get("kind") == "FunctionTemplateDecl":
                parts = ast_inner(member)
                levels = (_type_param_names(parts),)
                method = next(
                    (p for p in parts if p.get("kind") == "CXXMethodDecl"), {}
                )
            if method.get("name") == "operator()":
                self._function(method, scope, file, "public", "record", levels, member)

    def _thread_local(
        self, node: dict[str, Any], children: list[Any], file: str
    ) -> None:
        if not node.get("tls"):
            return
        constinit = any(
            isinstance(c, dict) and c.get("kind") == "ConstInitAttr" for c in children
        )
        symbol = undecorated_symbol(node) or str(node.get("name"))
        self._add(
            (keys.CONSTINIT_TLS if constinit else keys.PLAIN_TLS) + symbol, "", file
        )

    # -- resolution, once every class of the translation unit is known

    def _resolve_usings(self) -> None:
        namespace_rows: dict[tuple[str, str], tuple[set[Member], str]] = {}
        if any(
            str((node.get("target") or {}).get("id")) not in self._ids
            for _, node, _, _ in self._usings
        ):
            self._ids.update(instance_members(self._instance_nodes))
        for owner, node, file, access in self._usings:
            target = self._ids.get(str((node.get("target") or {}).get("id")))
            if target is None:
                continue
            record = self._classes.get(owner)
            # Access to an inherited constructor is the constructor's own.
            if record is not None:
                inherited = target[2] == CONSTRUCTOR
                if target[5] == "public" if inherited else access == "public":
                    record.using[target[2]].add(target)
                continue
            if access != "public" or target[0] == "variable":
                continue  # an enumerator import is ``enum_using_bindings``'s
            targets, _ = namespace_rows.setdefault((owner, target[2]), (set(), file))
            targets.add(target)
        for (owner, name), (targets, file) in namespace_rows.items():
            scope = f"{owner}::" if owner else ""
            self._add(f"{keys.USING}{scope}{name}", keys.encode_members(targets), file)

    def _friend_templates(
        self,
        children: list[Any],
        scope: tuple[str, ...],
        file: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        """A befriended function template, and a function a class template
        befriends: members of the enclosing namespace no record carries."""
        while scope and "::".join(scope) in self._classes:
            scope = scope[:-1]
        for child in children:
            kind = child.get("kind") if isinstance(child, dict) else None
            if kind == "FunctionTemplateDecl":
                parts, name = ast_inner(child), str(child.get("name") or "")
                self._template(
                    child, kind, name, parts, scope, file, "public", "record", levels
                )
            elif kind == "FunctionDecl" and levels:
                self._function(child, scope, file, "public", "record", levels, child)


def source_name_entries(
    root: dict[str, Any],
    wanted: Callable[[str], bool] | None = lambda file: True,
) -> list[SourceNameEntry]:
    """Every row of *root*, before any public-header filtering.

    Canonical types are read only for the headers that *wanted* accepts, and
    not at all without it: a C header needs none."""
    collector = _Collector(root)
    canonical = (
        []
        if wanted is None
        else canonical_type_rows(root, collector.slots, collector.pattern_names, wanted)
    )
    return [
        *collector.entries,
        *canonical,
        *scope_entries(root),
        *(
            (keys.MODULE_EXPORT + name, keys.module_export_value(*state), "")
            for name, state in module_export_rows(root).items()
        ),
    ]
