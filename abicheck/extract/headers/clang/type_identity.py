# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Resolve declaration type slots using the AST's scopes, aliases and using directives."""

from __future__ import annotations

import re
from typing import Any

from ....model import Fact
from ....model.callback_noexcept import (
    callable_pointer_type,
    direct_member_pointer_owner,
)
from ....model.identity import Namespace, entity_id_for_type
from ....model.type_label import qualified_spelling
from .ast_inner import ast_inner
from .callable_alias_types import member_pointer_owner_id, record_alias_target_id
from .completed_template_ids import completed_template_ids
from .context import _Decl, qualified_name
from .lexical_declarations import LexicalDeclarationIndex
from .member_pointer_references import (
    MemberPointerParameterFacts,
    MemberPointerReferences,
)
from .templates import (
    _specialization_spelling,
    _template_param_defaults,
    _template_param_kinds,
    _template_param_names,
)

_CV = re.compile(r"\b(?:const|volatile|restrict|struct|class|union|enum)\b")
#: Marks a name that matches two declarations at one depth (never confirmed).
_AMBIGUOUS = "\0ambiguous"
_INDIRECT_MEMBER_ALIAS = re.compile(
    r"(?:(?:const|volatile)\s+)*"
    r"(?P<alias>(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?:\s+(?:const|volatile)\b)*\s*(?:\*(?:\s*(?:const|volatile)\b)*|&&?)"
)
#: Builtin type words: a return of only these is a scalar, never a record.
_BUILTIN_WORDS = frozenset(
    {
        "void", "bool", "_Bool", "char", "wchar_t", "char8_t", "char16_t",
        "char32_t", "short", "int", "long", "float", "double", "signed", "unsigned",
    }
)  # fmt: skip


def _unwrap_type(spelling: str, *, strip_indirection: bool = True) -> str:
    # Only outer declarator wrappers are transparent. Template arguments
    # (including their pointers and cv qualifiers) belong to the identity.
    parts = []
    depth = 0
    start = 0
    for i, ch in enumerate(spelling):
        if ch == "<":
            if depth == 0:
                parts.append(_CV.sub("", spelling[start:i]))
                start = i
            depth += 1
        elif ch == ">":
            depth -= 1
            if depth == 0:
                parts.append(spelling[start : i + 1])
                start = i + 1
    suffix = spelling[start:]
    if strip_indirection:
        suffix = re.sub(r"[&*]|\[[^\]]*\]", "", suffix)
    parts.append(_CV.sub("", suffix))
    return " ".join("".join(parts).split())


def record_call_trait(node: dict[str, Any]) -> bool | None:
    data = node.get("definitionData")
    if not node.get("completeDefinition") or not isinstance(data, dict):
        return None
    if data.get("canPassInRegisters") is True:
        return True
    slots = [data.get(slot) or {} for slot in ("copyCtor", "moveCtor", "dtor")]
    if any(slot.get("nonTrivial") for slot in slots):
        return False
    # Clang omits a false flag. With every member trivial it is false only when
    # all copy and move constructors are deleted, which passes the class by
    # address too (Itanium C++ ABI 1.1, "non-trivial for the purposes of calls").
    if any(slot.get("userDeclared") for slot in slots[:2]) or any(
        slot.get("needsOverloadResolution") for slot in slots[:2]
    ):
        return False
    return None


def record_call_traits(root: dict[str, Any]) -> dict[str, bool]:
    """Clang's call-triviality decision on complete, named C++ definitions.

    Stay within namespace and record scopes. A local class or a template
    pattern cannot be joined by the qualified name of an ordinary record.
    """
    traits: dict[str, bool] = {}
    ambiguous: set[str] = set()

    def walk(
        node: dict[str, Any],
        scope: tuple[str, ...],
        template: dict[str, Any] | None = None,
    ) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind = child.get("kind")
            name = child.get("name")
            if kind == "LinkageSpecDecl":
                walk(child, scope)
            if kind == "ClassTemplateDecl":
                # Visit its concrete instantiations only. The primary pattern
                # has no single call convention for every possible argument.
                for specialization in ast_inner(child):
                    if (
                        isinstance(specialization, dict)
                        and specialization.get("kind")
                        == "ClassTemplateSpecializationDecl"
                    ):
                        walk({"inner": [specialization]}, scope, child)
                continue
            if kind == "ClassTemplateSpecializationDecl" and name:
                full = _specialization_spelling(child, name, None)
                if template and full:
                    short = _specialization_spelling(
                        child,
                        name,
                        _template_param_kinds(template),
                        _template_param_defaults(template),
                        _template_param_names(template),
                    )
                    trait = record_call_trait(child)
                    if short and short != full and trait is not None:
                        key = "::".join((*scope, short))
                        if key in traits:
                            ambiguous.add(key)
                        traits[key] = trait
                name = full
                kind = "CXXRecordDecl"
            if not name or kind not in ("NamespaceDecl", "CXXRecordDecl"):
                continue
            path = (*scope, name)
            if kind == "CXXRecordDecl":
                data = child.get("definitionData")
                if not child.get("completeDefinition") or not isinstance(data, dict):
                    continue
                key = "::".join(path)
                trait = record_call_trait(child)
                if trait is None:
                    continue
                if key in traits:
                    ambiguous.add(key)
                traits[key] = trait
            walk(child, path)

    walk(root, ())
    return {k: v for k, v in traits.items() if k not in ambiguous}


def _rendered_member_pointer_owners(
    records: list[_Decl], aliases: list[_Decl]
) -> dict[str, str]:
    """Join the owner's qualification as printed by Clang to named AST decls."""
    record_ids = {}
    unspelled_leaves = set()
    for entry in records:
        leaf = entry.node.get("name")
        record_id = entry.node.get("id")
        if not leaf or not record_id:
            continue
        if name := qualified_spelling(entity_id_for_type(entry.scope_path, leaf)):
            record_ids[record_id] = name
        else:
            # Clang can omit anonymous scopes entirely in its type spelling.
            unspelled_leaves.add(leaf)
    owners = {name: name for name in record_ids.values()}
    for entry in aliases:
        leaf = entry.node.get("name")
        if not leaf:
            continue
        if (
            name := qualified_spelling(entity_id_for_type(entry.scope_path, leaf))
        ) is None:
            unspelled_leaves.add(leaf)
        elif (record_id := record_alias_target_id(entry.node)) in record_ids:
            owners[name] = record_ids[record_id]
    return {
        name: owner
        for name, owner in owners.items()
        if name.rsplit("::", 1)[-1] not in unspelled_leaves
    }


class TypeIdentityIndex:
    """One parse-local index; ambiguous lookup never confirms a record identity."""

    def __init__(
        self,
        root: dict[str, Any],
        records: list[_Decl],
        enums: list[_Decl],
        aliases: list[_Decl],
    ):
        self.call_traits = record_call_traits(root)
        self.names = {
            "::".join((*e.scope, e.node["name"]))
            for e in (*records, *enums)
            if e.node.get("name")
        }
        self.aliases = {
            "::".join((*e.scope, e.node["name"])): e.node.get("type", {}).get(
                "desugaredQualType", e.node.get("type", {}).get("qualType", "")
            )
            for e in aliases
            if e.node.get("name")
        }
        self.known = self.names | self.aliases.keys() | self.call_traits.keys()
        self.completed = {
            short: full
            for short, full in completed_template_ids(root).items()
            if short not in self.known
        }
        self.known |= self.completed.keys()
        self.record_names = {
            "::".join((*e.scope, e.node["name"])) for e in records if e.node.get("name")
        }
        self.enum_names = {
            "::".join((*e.scope, e.node["name"])) for e in enums if e.node.get("name")
        }
        self.imports: dict[tuple[str, ...], list[str]] = {}
        self.namespace_ids: dict[str, str] = {}
        self.namespace_aliases: dict[str, str] = {}
        self._namespaces(root, ())
        self.type_ids = {
            e.node["id"]: "::".join((*e.scope, e.node["name"]))
            for e in (*records, *enums, *aliases)
            if e.node.get("id") and e.node.get("name")
        }
        self._usings(root, ())
        self.memo: dict[tuple[str, tuple[str, ...]], Fact[tuple[str, ...]]] = {}
        self._member_owner_decls = (records, aliases)
        self._rendered_member_owners: dict[str, str] | None = None
        self._root = root
        self._member_pointer_references: MemberPointerReferences | None = None
        self._lexical_declarations: LexicalDeclarationIndex | None = None
        self._member_pointer_owners: dict[str, str] = {}
        self._named_direct_member_aliases: dict[str, tuple[_Decl, str]] = {}
        for alias in aliases:
            alias_id = alias.node.get("id")
            info = alias.node.get("type", {})
            spelling = info.get("desugaredQualType", info.get("qualType", ""))
            if not alias_id or ("*" not in spelling and not spelling.endswith("&")):
                continue
            evidence = member_pointer_owner_id(alias.node)
            if evidence is None:
                continue
            owner_id, indirect = evidence
            owner = self.type_ids.get(owner_id)
            if owner is None:
                continue
            self._member_pointer_owners[alias_id] = owner
            if not indirect and all(
                isinstance(seg, Namespace) for seg in alias.scope_path
            ):
                self._named_direct_member_aliases[qualified_name(alias)] = (
                    alias,
                    owner,
                )

    def member_pointer_owner(
        self, parameter: dict[str, Any], entry: _Decl
    ) -> str | None:
        info = parameter.get("type", {})
        if alias_id := info.get("typeAliasDeclId"):
            return self._member_pointer_owners.get(alias_id)
        spelling = info.get("qualType", "")
        if (
            entry.in_template
            or entry.template_param_kinds
            or ("*" not in spelling and not spelling.endswith("&"))
        ):
            return None
        if "::*" not in spelling:
            return self._indirect_member_alias_owner(spelling, entry)
        owner = direct_member_pointer_owner(spelling)
        if owner is None:
            return None
        if self._rendered_member_owners is None:
            self._rendered_member_owners = _rendered_member_pointer_owners(
                *self._member_owner_decls
            )
        # The qualifier is Clang's printed declaration identity. A bare owner
        # can be a global record even inside a namespace with a namesake.
        return self._rendered_member_owners.get(owner)

    def member_pointer_parameter(
        self, parameter: dict[str, Any], entry: _Decl
    ) -> MemberPointerParameterFacts:
        facts: MemberPointerParameterFacts = {}
        owner = self.member_pointer_owner(parameter, entry)
        raw = parameter.get("type", {}).get("qualType", "")
        if owner is None and (
            "::*" not in raw or entry.in_template or entry.template_param_kinds
        ):
            return facts
        if self._member_pointer_references is None:
            self._member_pointer_references = MemberPointerReferences(self._root)
        if owner is None:
            direct = self._member_pointer_references.resolve_direct(
                raw, entry.node, entry.scope
            )
            if direct is None:
                return facts
            facts["member_pointer_owner"] = direct.owner
            if direct.is_reference:
                facts["resolved_member_pointer_reference"] = direct.spelling
            elif callable_pointer_type(direct.spelling) is None:
                facts["resolved_member_pointer_type"] = direct.spelling
            return facts
        facts["member_pointer_owner"] = owner
        reference = self._member_pointer_references.resolve(
            parameter, entry.node, entry.scope
        )
        if reference is not None:
            facts["resolved_member_pointer_reference"] = reference
        elif (
            value := self._member_pointer_references.resolve(
                parameter, entry.node, entry.scope, by_value=True
            )
        ) is not None:
            facts["resolved_member_pointer_type"] = value
        return facts

    def _indirect_member_alias_owner(self, spelling: str, entry: _Decl) -> str | None:
        # Clang records no TypeAliasDecl ID beneath a pointer or reference.
        # In ordinary namespaces, a visible alias can be joined by name.
        if not self._named_direct_member_aliases or entry.node.get(
            "parentDeclContextId"
        ):
            return None
        match = _INDIRECT_MEMBER_ALIAS.fullmatch(spelling)
        if match is None:
            return None
        path = self.lexical_declarations.visible_name_path(
            match["alias"], entry.scope, entry.node
        )
        if (
            path is None
            or (target := self._named_direct_member_aliases.get("::".join(path)))
            is None
        ):
            return None
        alias, owner = target
        return (
            owner
            if self.lexical_declarations.file_scope_alias_visible(
                alias.scope, alias.node, entry.node
            )
            else None
        )

    @property
    def lexical_declarations(self) -> LexicalDeclarationIndex:
        if self._lexical_declarations is None:
            self._lexical_declarations = LexicalDeclarationIndex(self._root)
        return self._lexical_declarations

    def _namespaces(self, node: dict[str, Any], scope: tuple[str, ...]) -> None:
        # Same shape contract as the parser's own walk (dumper_clang._walk):
        # a non-object node holds no declaration to index.
        if not isinstance(node, dict):
            return
        if node.get("kind") == "NamespaceDecl" and node.get("name"):
            scope = (*scope, node["name"])
            self.namespace_ids[node.get("id", "")] = "::".join(scope)
        for child in ast_inner(node):
            if isinstance(child, dict) and child.get("kind") in (
                "NamespaceDecl",
                "TranslationUnitDecl",
            ):
                self._namespaces(child, scope)

    def _usings(self, node: dict[str, Any], scope: tuple[str, ...]) -> None:
        # Same shape contract as the parser's own walk (dumper_clang._walk):
        # a non-object node holds no declaration to index.
        if not isinstance(node, dict):
            return
        if node.get("kind") == "NamespaceDecl" and node.get("name"):
            scope = (*scope, node["name"])
        if node.get("kind") == "NamespaceAliasDecl" and node.get("name"):
            target = self.namespace_ids.get(
                node.get("aliasedNamespace", {}).get("id", "")
            )
            if target:
                self.namespace_aliases["::".join((*scope, node["name"]))] = target
        if node.get("kind") == "UsingShadowDecl":
            ref = node.get("target", {})
            target = self.type_ids.get(ref.get("id"))
            if target and ref.get("name"):
                key = "::".join((*scope, ref["name"]))
                if key != target:
                    self.aliases[key] = "::" + target
                    self.known.add(key)
        if node.get("kind") == "UsingDirectiveDecl":
            target = node.get("nominatedNamespace", {})
            name = self.namespace_ids.get(target.get("id", ""))
            if name:
                self.imports.setdefault(scope, []).append(name)
        for child in ast_inner(node):
            if isinstance(child, dict) and child.get("kind") in (
                "NamespaceDecl",
                "TranslationUnitDecl",
                "UsingShadowDecl",
                "UsingDirectiveDecl",
                "NamespaceAliasDecl",
                "LinkageSpecDecl",
            ):
                self._usings(child, scope)

    def resolve(self, spelling: str, scope: tuple[str, ...]) -> Fact[tuple[str, ...]]:
        key = spelling, scope
        if key not in self.memo:
            self.memo[key] = self._resolve(spelling, scope, set())
        return self.memo[key]

    def _resolve(
        self, spelling: str, scope: tuple[str, ...], seen: set[str]
    ) -> Fact[tuple[str, ...]]:
        name = _unwrap_type(spelling)
        if not name or "(" in name or name in seen:
            return Fact.not_collected()
        found = self._match_name(name, scope)
        if found is None or found is _AMBIGUOUS:
            return Fact.not_collected()
        if found in self.aliases:
            return self._resolve(
                self.aliases[found], tuple(found.split("::")[:-1]), seen | {name}
            )
        return Fact.present((found,))

    def _match_name(self, name: str, scope: tuple[str, ...]) -> str | None:
        """The one declaration *name* means from *scope*, ``_AMBIGUOUS`` when
        two match at the same depth, or ``None`` when none does."""
        rooted = name.startswith("::")
        name = name.removeprefix("::")
        depths = (0,) if rooted else range(len(scope), -1, -1)
        for depth in depths:
            prefix = scope[:depth]
            candidates = ["::".join((*prefix, name))]
            if not rooted:
                candidates.extend(
                    f"{ns}::{name}" for ns in self.imports.get(prefix, ())
                )
            head, separator, tail = name.partition("::")
            if separator and self.namespace_aliases:
                alias = self.namespace_aliases.get("::".join((*prefix, head)))
                if alias:
                    candidates.append(f"{alias}::{tail}")
            matches = set(candidates) & self.known
            if len(matches) > 1:
                return _AMBIGUOUS
            if matches:
                match = next(iter(matches))
                return self.completed.get(match, match)
        return None

    def parameter_call_trait(
        self, spelling: str, scope: tuple[str, ...]
    ) -> Fact[bool] | None:
        identities = self.resolve(spelling, scope).value
        if not identities or identities[0] not in self.call_traits:
            return None
        if self.by_value_fact(spelling, scope).value is not True:
            return None
        return Fact.present(self.call_traits[identities[0]])

    def by_value_fact(self, spelling: str, scope: tuple[str, ...]) -> Fact[bool]:
        """Whether *spelling* is a record returned by value (``Function.return_by_value_fact``).

        Read from the declared type, not the name: a pointer or reference
        declarator (the desugared return ``QualType``'s own suffix, taken before
        any alias is looked through) is not by value, and a typedef is followed to
        its target. A name that resolves to a record declaration is by value; one
        that resolves to an enumeration or a builtin is not. Anything else (an
        unresolved or ambiguous name, a function type, an unresolved template instance) is
        undetermined, so the fact is not collected.
        """
        answer = self._by_value(spelling, scope, frozenset())
        return Fact.not_collected() if answer is None else Fact.present(answer)

    def _by_value(
        self, spelling: str, scope: tuple[str, ...], seen: frozenset[str]
    ) -> bool | None:
        text = (
            _unwrap_type(spelling, strip_indirection=False)
            if "<" in spelling
            else " ".join(_CV.sub(" ", spelling).split())
        )
        if not text or "(" in text:
            return None
        if text.endswith(("*", "&")):
            return False
        if set(text.split()) <= _BUILTIN_WORDS:
            return False
        if text in seen:
            return None
        found = self._match_name(text, scope)
        if found is None or found is _AMBIGUOUS:
            return None
        if found in self.aliases:
            return self._by_value(
                self.aliases[found],
                tuple(found.split("::")[:-1]),
                seen | {text},
            )
        if found in self.record_names or found in self.call_traits:
            return True
        if found in self.enum_names:
            return False
        return None
