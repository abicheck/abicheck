# SPDX-License-Identifier: Apache-2.0
"""Collect the source-only names of ``model/source_name_table`` from a Clang AST.

Both header backends use it: the clang backend over its own AST, castxml over
the AST its clang join parsed.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ....model import source_name_table as keys
from ....model.source_name_table import CONSTRUCTOR, Member
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from .ast_inner import ast_inner
from .attributes import _function_qualifiers
from .concept_constraints import _type_param_names, _without_auto_constraints
from .context import (
    has_explicit_asm_label,
    is_builtin_file,
    node_file,
    undecorated_symbol,
)
from .expr import _initializer_value
from .module_exports import module_export_rows
from .return_type import return_type
from .special_members import special_members
from .template_default_entries import positional_spelling
from .template_rows import (
    CLASS_SPECIALIZATIONS,
    merge_parameters,
    parameter_kinds,
    public_member_names,
    template_body,
    written_specialization,
)

__all__ = [
    "NO_SOURCE_NAMES",
    "SourceNameEntry",
    "public_source_names",
    "source_name_entries",
]

#: ``(row key, value, declaring header)``.
SourceNameEntry = tuple[str, str, str]

_CLASS_NAME = re.compile(r"\w+(?:::\w+)*")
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
_ATTRIBUTES = {
    "WarnUnusedResultAttr": "warn_unused_result",
    "NoReturnAttr": "noreturn",
    "CXX11NoReturnAttr": "noreturn",
    "PureAttr": "pure",
    "ConstAttr": "const",
    "C11NoReturnAttr": "noreturn",
    "FormatAttr": "format",
    "FormatArgAttr": "format_arg",
    "RestrictAttr": "malloc",
    "AllocSizeAttr": "alloc_size",
    "AllocAlignAttr": "alloc_align",
    "AssumeAlignedAttr": "assume_aligned",
    "ReturnsTwiceAttr": "returns_twice",
    "SentinelAttr": "sentinel",
}
#: The rows of headers that spell none of these constructs.
NO_SOURCE_NAMES: list[SourceNameEntry] = [
    (keys.TEMPLATES_MODELLED, "", ""),
    (keys.SPECIALIZATIONS_MODELLED, "", ""),
    (keys.SCOPES_MODELLED, ",".join(sorted(set(_ATTRIBUTES.values()))), ""),
]

_NAMESPACES = frozenset({"NamespaceDecl", "NamespaceAliasDecl", "UsingDirectiveDecl"})
_TEMPLATES = frozenset(
    {"ClassTemplateDecl", "FunctionTemplateDecl", "TypeAliasTemplateDecl"}
)
_PATTERNS = _FUNCTIONS | _RECORDS | {"TypeAliasDecl"}
_VALUES = frozenset({"FieldDecl", "VarDecl", "EnumConstantDecl"})


@dataclass
class _Class:
    file: str
    parents: list[tuple[str, str]] = field(default_factory=list)
    #: name -> ``(kind, parameters, symbol, access)`` per declaration.
    members: dict[str, list[tuple[str, str, str, str]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    #: names a using-declaration brings in -> its public targets.
    using: dict[str, set[Member]] = field(default_factory=lambda: defaultdict(set))


def _type_text(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


def _base_name(spelled: str) -> str:
    """A base type's name without its template arguments."""
    return spelled.partition("<")[0].removeprefix("typename ").strip().lstrip(":")


class _Collector:
    def __init__(self, root: dict[str, Any]) -> None:
        self.entries: list[SourceNameEntry] = []
        self._classes: dict[str, _Class] = {}
        #: declaration id -> ``(kind, owner, name, parameters, symbol, access)``.
        self._ids: dict[str, Member] = {}
        self._namespaces: dict[str, str] = {}
        self._functions: dict[str, tuple[list[Any], str]] = {}
        self._variables: dict[str, tuple[dict[str, str], str]] = {}
        self._specializations: dict[str, tuple[dict[str, str], str]] = {}
        self._members: dict[str, tuple[dict[str, list[str]], str]] = {}
        self._bodies: dict[str, tuple[dict[str, str], str]] = {}
        self._parameters: dict[str, tuple[list[str], str]] = {}
        self._special: dict[str, dict[str, str]] = {}
        self._usings: list[tuple[str, dict[str, Any], str, str]] = []
        self.entries.extend(NO_SOURCE_NAMES)
        #: ``(class, befriended class as spelled or declared, file)``.
        self._friends: list[tuple[str, str, str]] = []
        self._walk(root, (), "", "public", "namespace", ())
        self._resolve_usings()
        self._class_rows()
        self._friend_rows()
        for name, (types, file) in self._functions.items():
            self._add(keys.TEMPLATE_FUNCTION + name, json.dumps(sorted(types)), file)
        for name, (parameters, file) in self._parameters.items():
            self._add(keys.TEMPLATE_PARAMETERS + name, json.dumps(parameters), file)
        for name, (names, file) in self._members.items():
            self._add(
                keys.TEMPLATE_MEMBERS + name, json.dumps(names, sort_keys=True), file
            )
        for family, tables in (
            (keys.TEMPLATE_VARIABLE, self._variables),
            (keys.TEMPLATE_SPECIALIZATIONS, self._specializations),
            (keys.TEMPLATE_BODIES, self._bodies),
        ):
            for name, (values, file) in tables.items():
                self._add(family + name, json.dumps(values, sort_keys=True), file)

    def _add(self, key: str, value: str, file: str) -> None:
        if file and not is_builtin_file(file):
            self.entries.append((key, value, file))

    # -- traversal: every node, in order, because clang writes ``loc.file`` only
    # where it changes; *mode* says what a node's children may record.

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
        if mode != "off" and access == "public" or mode == "record":
            child_scope, child_mode, child_levels = self._declaration(
                node, kind, name, children, scope, file, access, mode, levels
            )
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
        if kind in _NAMESPACES:
            return self._namespace_row(node, kind, name, scope, file, levels)
        if kind in _VARIABLE_SPECIALIZATIONS:
            self._variable_specialization(node, children, qualified, file, levels)
            return off
        if kind in CLASS_SPECIALIZATIONS:
            if (written := written_specialization(node, levels, file)) is not None:
                table, _ = self._specializations.setdefault(qualified, ({}, file))
                table[written[0]] = written[1]
                self._member_names(qualified, written[0], node, file)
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
            return (*scope, name), "record", levels
        if kind in _FUNCTIONS:
            self._function(node, scope, file, access, mode, levels, node)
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
            if levels and mode == "record":
                self._alias(node, qualified, file, access, levels)
        elif kind in _VALUES and name:
            self._remember(node, "variable", owner, name, "", access)
            if kind == "VarDecl":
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
            self._function(
                pattern, scope, file, access, mode, inner, node, template=True
            )
            return
        qualified = "::".join((*scope, name))
        self._remember(node, "type", "::".join(scope), name, "", access)
        if kind == "ClassTemplateDecl":
            self._record(pattern, qualified, file)
            self._class_template(pattern, qualified, scope, name, file, access, inner)
        else:
            self._alias(pattern, qualified, file, access, inner)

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
        if not node.get("completeDefinition") or access != "public":
            return False
        qualified = "::".join((*scope, name))
        self._record(node, qualified, file)
        if not levels:
            offered = special_members(node, self._special)
            self._special[qualified] = offered
            value = json.dumps(offered, sort_keys=True)
            self._add(keys.SPECIAL_MEMBERS + qualified, value, file)
        return True

    def _namespace(self, reference: dict[str, Any]) -> str:
        return self._namespaces.get(
            str(reference.get("id")), str(reference.get("name") or "")
        )

    def _record(self, node: dict[str, Any], qualified: str, file: str) -> None:
        if not node.get("completeDefinition"):
            return
        self._classes[qualified] = _Class(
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
        fields: list[list[str]] = []
        here = file
        for child in ast_inner(pattern):
            if not isinstance(child, dict):
                continue
            if child.get("kind") == "AccessSpecDecl":
                running = str(child.get("access") or running)
            if child.get("kind") == "FieldDecl":
                fields.append(
                    [
                        str(child.get("name") or ""),
                        positional_spelling(_type_text(child), levels),
                    ]
                )
            here = self._walk(child, (*scope, name), here, running, "record", levels)
        bases = [
            positional_spelling(_type_text(base), levels)
            for base in pattern.get("bases") or ()
            if isinstance(base, dict)
        ]
        self._add(keys.TEMPLATE_CLASS + qualified, json.dumps([bases, fields]), file)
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
        template: bool = False,
    ) -> None:
        if node.get("isImplicit"):
            return
        owner = "::".join(scope)
        constructor = node.get("kind") == "CXXConstructorDecl"
        name = CONSTRUCTOR if constructor else str(node.get("name") or "")
        if not name:
            return
        parameters = [
            positional_spelling(_type_text(c), levels)
            for c in ast_inner(node)
            if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
        ]
        qualifiers = _function_qualifiers(_type_text(node))
        suffix = "".join(
            f" {word}"
            for word in qualifiers.replace("&&", " && ").split()
            if word in {"const", "volatile", "&", "&&"}
        )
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
        tokens = {
            token
            for child in ast_inner(node)
            if isinstance(child, dict)
            and (token := _ATTRIBUTES.get(str(child.get("kind"))))
        }
        if symbol and not levels and not has_explicit_asm_label(node):
            if tokens:
                self._add(keys.ATTRIBUTES + symbol, ",".join(sorted(tokens)), file)
        if levels and (template or mode == "record"):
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
            rows, _ = self._functions.setdefault(qualified, ([], file))
            if row not in rows:
                rows.append(row)
            if (body := template_body(node, levels, file)) is not None:
                self._bodies.setdefault(qualified, ({}, file))[0][params] = body

    def _alias(
        self,
        node: dict[str, Any],
        qualified: str,
        file: str,
        access: str,
        levels: tuple[tuple[str, ...], ...],
    ) -> None:
        if access == "public" and node.get("kind") != "EnumDecl":
            spelled = positional_spelling(_type_text(node), levels)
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
            positional_spelling(_type_text(c), levels) or str(c.get("value", "?"))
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

    def _reachable(
        self, name: str, record: _Class, seen: frozenset[str] = frozenset()
    ) -> set[Member]:
        """The public base members lookup of *name* finds through public bases."""
        found: set[Member] = set()
        for base, access in record.parents:
            target = self._classes.get(base)
            if access != "public" or target is None or base in seen:
                continue
            own = target.members.get(name)
            if own or target.using.get(name):
                found |= {
                    (kind, base, name, params, symbol, member_access)
                    for kind, params, symbol, member_access in own or ()
                    if member_access == "public"
                }
                found |= target.using.get(name, set())
            else:
                found |= self._reachable(name, target, seen | {base})
        return found

    def _declared_in_a_base(self, name: str, record: _Class, depth: int = 0) -> bool:
        return depth < 32 and any(
            (base := self._classes.get(spelled)) is not None
            and (
                name in base.members or self._declared_in_a_base(name, base, depth + 1)
            )
            for spelled, _ in record.parents
        )

    def _class_rows(self) -> None:
        self._link_bases()
        for owner, record in self._classes.items():
            for name, targets in record.using.items():
                self._add(
                    f"{keys.USING}{owner}::{name}",
                    keys.encode_members(targets),
                    record.file,
                )
            if not record.parents:
                continue
            nonpublic = sorted(b for b, access in record.parents if access != "public")
            if nonpublic:
                self._add(
                    keys.NONPUBLIC_BASES + owner, json.dumps(nonpublic), record.file
                )
            for name, own in record.members.items():
                if name != CONSTRUCTOR and not self._declared_in_a_base(name, record):
                    continue
                lists = {params for _, params, _, access in own if access == "public"}
                key = f"{owner}::{name}"
                self._add(keys.OWN + key, json.dumps(sorted(lists)), record.file)
                if name == CONSTRUCTOR:
                    continue
                exposed = {
                    (m[0], m[1], m[2], m[3], m[4]) for m in record.using.get(name, ())
                }
                hidden = {
                    member
                    for member in self._reachable(name, record)
                    if member[:5] not in exposed
                }
                if hidden:
                    self._add(
                        keys.HIDDEN + key, keys.encode_members(hidden), record.file
                    )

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

    def _friend_rows(self) -> None:
        declared = {
            f"{owner}::{name}" if owner else name
            for kind, owner, name, *_ in self._ids.values()
            if kind == "type"
        }
        for owner, spelled, file in self._friends:
            name = spelled.split(" ", 1)[-1].lstrip(":")
            if not _CLASS_NAME.fullmatch(name):
                continue  # a specialization, or a parameter of the template
            # A member class has its owner's access already.
            if not name.startswith(f"{owner}::"):
                state = (
                    "defined"
                    if name in self._classes
                    else ""
                    if name in declared
                    else keys.FRIEND_ONLY
                )
                self._add(f"{keys.FRIEND_CLASS}{owner} {name}", state, file)

    def _link_bases(self) -> None:
        """Replace each base spelling with the class it names from its scope."""
        for owner, record in self._classes.items():
            scopes = owner.split("::")[:-1]
            linked = []
            for spelled, access in record.parents:
                candidates = [
                    "::".join((*scopes[:end], spelled))
                    for end in range(len(scopes), -1, -1)
                ]
                name = next((c for c in candidates if c in self._classes), spelled)
                linked.append((name, access))
            record.parents = linked


def source_name_entries(root: dict[str, Any]) -> list[SourceNameEntry]:
    """Every row of *root*, before any public-header filtering."""
    return [
        *_Collector(root).entries,
        *(
            (keys.MODULE_EXPORT + name, keys.module_export_value(*state), "")
            for name, state in module_export_rows(root).items()
        ),
    ]


def public_source_names(
    entries: list[SourceNameEntry] | None,
    headers: list[tuple[str, ...]],
    dirs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, str] | None:
    """The rows a public header declares; ``None`` when not modelled."""
    if entries is None or not have_public_set:
        return None
    return {
        key: value
        for key, value, file in sorted(entries)
        if not file
        or classify_origin(file, headers, dirs, have_public_set=True)
        == ScopeOrigin.PUBLIC_HEADER
    }
