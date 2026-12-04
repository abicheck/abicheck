# SPDX-License-Identifier: Apache-2.0
"""Point-of-declaration evidence from ordinary Clang lexical scopes."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .callable_alias_types import record_alias_target_id

_TYPE_ALIASES = {"TypeAliasDecl", "TypedefDecl"}
_DECLARATIONS = {"FunctionDecl", "CXXMethodDecl"} | _TYPE_ALIASES
_ORDERED_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "RecordDecl"}
_NAMED_TARGETS = _ORDERED_SCOPES | {"EnumDecl"} | _TYPE_ALIASES
LexicalScope = tuple[str, ...] | int
NamePath = tuple[str, ...]
BaseLink = tuple[NamePath, bool]


class LexicalDeclarationIndex:
    """Declaration positions and named bindings in namespaces and records."""

    def __init__(self, root: dict[str, Any]) -> None:
        self.positions: dict[int, int] = {}
        self.namespace_functions: set[int] = set()
        self.method_owners: dict[int, int] = {}
        self.bindings: dict[tuple[LexicalScope, str], tuple[int, str | None]] = {}
        self._record_members: dict[
            NamePath, dict[str, tuple[int, NamePath | None]]
        ] = {}
        self._class_bases: dict[NamePath, tuple[int, tuple[BaseLink, ...]]] = {}
        self._bases_by_node: dict[int, tuple[BaseLink, ...]] = {}
        self.opaque: dict[tuple[str, ...], int] = {}
        self._implicit_bindings: dict[tuple[str, ...], int] = {}
        self._directives: dict[
            tuple[str, ...], list[tuple[int, tuple[str, ...] | None]]
        ] = {}
        self._paths_by_id: dict[str, tuple[str, ...]] = {}
        self._record_ids_by_alias: dict[str, str] = {}
        self._record_ids_by_qualifier: dict[NamePath, str] = {}
        self._unqualified_member_targets: dict[NamePath, str] = {}
        self._specializations: dict[str, tuple[int, dict[str, Any]]] = {}
        self._specialization_predecessors: dict[str, str] = {}
        pending: list[tuple[Any, LexicalScope, tuple[str, ...] | None]] = [
            (root, (), ())
        ]
        position = 0
        while pending:
            node, scope, path = pending.pop()
            if not isinstance(node, dict):
                continue
            kind = node.get("kind")
            if node.get("isImplicit") and kind != "UsingShadowDecl":
                continue
            position += 1
            name = node.get("name")
            if isinstance(scope, tuple) and not node.get("parentDeclContextId"):
                if kind == "ClassTemplateSpecializationDecl":
                    self._record_specialization(node, position)
                elif kind == "ClassTemplateDecl":
                    for child in ast_inner(node):
                        if (
                            isinstance(child, dict)
                            and child.get("kind") == "ClassTemplateSpecializationDecl"
                        ):
                            self._record_specialization(child, position)
            if kind in _DECLARATIONS:
                self.positions[id(node)] = position
            if (
                kind in _TYPE_ALIASES
                and path is not None
                and name
                and not node.get("parentDeclContextId")
                and isinstance(alias_id := node.get("id"), str)
                and (target_id := record_alias_target_id(node)) is not None
            ):
                self._record_ids_by_alias[alias_id] = target_id
                self._record_ids_by_qualifier.setdefault((*path, name), target_id)
                if (
                    isinstance(scope, int)
                    and record_alias_target_id(node, cv_unqualified=True) is not None
                ):
                    self._unqualified_member_targets.setdefault(
                        (*path, name), target_id
                    )
            self._record_binding(node, scope, path, position)
            if kind in {"TranslationUnitDecl", "LinkageSpecDecl"}:
                child_scope = scope
                child_path = path
            elif (
                kind in _ORDERED_SCOPES
                and name
                and not node.get("isInline")
                and not node.get("parentDeclContextId")
            ):
                child_scope = (
                    (*scope, name)
                    if isinstance(scope, tuple) and kind == "NamespaceDecl"
                    else id(node)
                )
                if isinstance(child_scope, tuple):
                    child_path = child_scope
                elif path is not None and node.get("completeDefinition") is True:
                    child_path = (*path, name)
                    self._record_members.setdefault(child_path, {})
                    self._record_class_bases(node, scope, child_path, position)
                else:
                    child_path = None
            else:
                continue
            pending.extend(
                (child, child_scope, child_path) for child in reversed(ast_inner(node))
            )

    def file_scope_alias_visible(
        self, scope: tuple[str, ...], alias: dict[str, Any], function: dict[str, Any]
    ) -> bool:
        """An earlier alias in an ordinary namespace visible at file scope."""
        function_at = self.positions.get(id(function))
        if id(function) not in self.namespace_functions or function_at is None:
            return False
        if self.positions.get(id(alias), function_at) >= function_at:
            return False
        return all(
            self.opaque.get(scope[:depth], function_at) >= function_at
            for depth in range(len(scope) + 1)
        )

    def visible_name_path(
        self, spelling: str, scope: tuple[str, ...], function: dict[str, Any]
    ) -> tuple[str, ...] | None:
        """Resolve a name through ordinary namespaces and supported class members."""
        function_at = self.positions.get(id(function))
        if id(function) not in self.namespace_functions or function_at is None:
            return None
        return self._resolve_visible(spelling, scope, function_at)

    def direct_base_links(self, node: dict[str, Any]) -> tuple[BaseLink, ...] | None:
        return self._bases_by_node.get(id(node))

    def specialization_member_record_id(
        self, spelling: str, scope: NamePath, function: dict[str, Any]
    ) -> str | None:
        """Find an unqualified record alias in a concrete specialization."""
        qualifier, _, member = spelling.rpartition("::")
        if (
            not qualifier
            or (path := self.visible_name_path(qualifier, scope, function)) is None
        ):
            return None
        record_id = self._record_ids_by_qualifier.get(path)
        function_at = self.positions[id(function)]
        seen = set()
        while record_id is not None and record_id not in seen:
            definition = self._specializations.get(record_id)
            if definition is None:
                return None
            position, node = definition
            if position >= function_at or member == node.get("name"):
                return None
            matches = [
                child
                for child in ast_inner(node)
                if isinstance(child, dict)
                and not child.get("isImplicit")
                and self._declares_member_name(child, member)
            ]
            if matches:
                if len(matches) != 1:
                    return None
                declaration = matches[0]
                if declaration.get("kind") in _TYPE_ALIASES:
                    return record_alias_target_id(declaration, cv_unqualified=True)
                if declaration.get("kind") == "UsingDecl":
                    return self._imported_member_record_id(node, member)
                return None
            if any(
                isinstance(child, dict) and child.get("kind") == "UsingEnumDecl"
                for child in ast_inner(node)
            ):
                return None
            seen.add(record_id)
            record_id = self._single_specialized_base(node)
            if record_id is None:
                return self._ordinary_inherited_member(
                    node, member, position, function_at
                )
        return None

    def _single_specialized_base(self, node: dict[str, Any]) -> str | None:
        bases = node.get("bases")
        if (
            not isinstance(bases, list)
            or len(bases) != 1
            or not isinstance(bases[0], dict)
        ):
            return None
        info = bases[0].get("type")
        if not isinstance(info, dict) or not isinstance(
            alias_id := info.get("typeAliasDeclId"), str
        ):
            return None
        record_id = self._record_ids_by_alias.get(alias_id)
        return record_id if record_id in self._specializations else None

    def _ordinary_inherited_member(
        self, node: dict[str, Any], member: str, position: int, function_at: int
    ) -> str | None:
        links = self._resolved_base_links(node, (), position, stable_identity=True)
        if links is None:
            return None
        target = self._lookup_class_member(links, member, function_at)
        return (
            self._unqualified_member_targets.get(target) if target is not None else None
        )

    @staticmethod
    def _declares_member_name(child: dict[str, Any], member: str) -> bool:
        name = child.get("name")
        return isinstance(name, str) and name.rsplit("::", 1)[-1] == member

    def _imported_member_record_id(
        self, node: dict[str, Any], member: str
    ) -> str | None:
        targets: dict[str, dict[str, Any]] = {}
        for child in ast_inner(node):
            if not isinstance(child, dict) or child.get("kind") != "UsingShadowDecl":
                continue
            target = child.get("target")
            if not isinstance(target, dict) or target.get("name") != member:
                continue
            decl_id = target.get("id")
            if target.get("kind") not in _TYPE_ALIASES or not isinstance(decl_id, str):
                return None
            targets.setdefault(decl_id, child)
        if len(targets) != 1:
            return None
        decl_id, shadow = next(iter(targets.items()))
        if (path := self._paths_by_id.get(decl_id)) is not None:
            return self._unqualified_member_targets.get(path)
        # Clang can embed either the selected type alias declaration or the
        # typedef type referring to it. Require the same declaration ID.
        children = ast_inner(shadow)
        if len(children) != 1 or not isinstance(target_type := children[0], dict):
            return None
        if (
            target_type.get("kind") in _TYPE_ALIASES
            and target_type.get("id") == decl_id
        ):
            return record_alias_target_id(target_type, cv_unqualified=True)
        typed_declaration = target_type.get("decl")
        if (
            target_type.get("kind") == "TypedefType"
            and isinstance(typed_declaration, dict)
            and typed_declaration.get("id") == decl_id
        ):
            return record_alias_target_id(shadow, cv_unqualified=True)
        return None

    def _record_specialization(self, node: dict[str, Any], position: int) -> None:
        record_id = node.get("id")
        if not isinstance(record_id, str):
            return
        if isinstance(previous := node.get("previousDecl"), str):
            self._specialization_predecessors[record_id] = previous
        if node.get("completeDefinition") is not True:
            return
        # Clang can reference an earlier redeclaration of the specialization.
        # Keep the completed body's own declaration point on every such ID.
        while record_id not in self._specializations:
            self._specializations[record_id] = (position, node)
            previous = self._specialization_predecessors.get(record_id)
            if previous is None:
                break
            record_id = previous

    def _record_class_bases(
        self, node: dict[str, Any], scope: LexicalScope, path: NamePath, position: int
    ) -> None:
        links = self._resolved_base_links(node, scope, position)
        if links is None or any(base == path for base, _ in links):
            return
        self._class_bases[path] = (position, links)
        if links:
            self._bases_by_node[id(node)] = links

    def _resolved_base_links(
        self,
        node: dict[str, Any],
        scope: LexicalScope,
        position: int,
        *,
        stable_identity: bool = False,
    ) -> tuple[BaseLink, ...] | None:
        bases = node.get("bases") or ()
        if not isinstance(bases, (list, tuple)):
            return None
        resolved = []
        for specifier in bases:
            if not isinstance(scope, tuple) or not isinstance(specifier, dict):
                return None
            info = specifier.get("type")
            if not isinstance(info, dict):
                return None
            if stable_identity and not isinstance(info.get("typeAliasDeclId"), str):
                # Substitution can change the scope in which a relative
                # spelling was formed. Use declaration IDs or absolute names.
                spelling = info.get("qualType")
                if not isinstance(spelling, str) or not spelling.startswith("::"):
                    return None
            base = self._resolve_base_path(info, scope, position)
            if base is None or base not in self._record_members:
                return None
            resolved.append((base, specifier.get("isVirtual") is True))
        return tuple(resolved)

    def _resolve_base_path(
        self, info: dict[str, Any], scope: NamePath, position: int
    ) -> NamePath | None:
        alias_id = info.get("typeAliasDeclId")
        if isinstance(alias_id, str):
            target_id = self._record_ids_by_alias.get(alias_id)
            # The desugared spelling can be relative to the alias's scope.
            # Clang's record ID also covers aliases declared before the
            # target's complete definition.
            return self._paths_by_id.get(target_id) if target_id is not None else None
        spelling = info.get("qualType")
        if alias_id is not None or not isinstance(spelling, str):
            return None
        base = self._resolve_visible(spelling, scope, position)
        canonical = info.get("desugaredQualType")
        if (
            base is not None
            and canonical
            and (
                not isinstance(canonical, str)
                or canonical.removeprefix("::") != "::".join(base)
            )
        ):
            return None
        return base

    def _resolve_visible(
        self, spelling: str, scope: NamePath, function_at: int
    ) -> NamePath | None:
        name = tuple(spelling.removeprefix("::").split("::"))
        if spelling.startswith("::"):
            return self._resolve_path(name, function_at)
        # A relative qualified name looks up only its first component outward.
        # A closer binding blocks a fallback, even if we cannot resolve its tail.
        for depth in range(len(scope), -1, -1):
            base = scope[:depth]
            if self.opaque.get(base, function_at) < function_at:
                return self._resolve_directive(name, scope, function_at)
            binding = self.bindings.get((base, name[0]))
            if binding is not None and binding[0] < function_at:
                return self._resolve_path((*base, *name), function_at)
        return None

    def _resolve_directive(
        self, name: tuple[str, ...], scope: tuple[str, ...], function_at: int
    ) -> tuple[str, ...] | None:
        """Resolve ordinary bindings and using-directives from inside out."""
        pending: list[tuple[tuple[str, ...], tuple[str, ...] | None]] = [
            (scope[:depth], scope[:depth]) for depth in range(len(scope) + 1)
        ]
        visited: set[tuple[str, ...]] = set()
        candidates: dict[int, set[tuple[str, ...]]] = {}
        while pending:
            origin, target = pending.pop()
            if (
                target is None
                or self._implicit_bindings.get(target, function_at) < function_at
            ):
                return None
            if target in visited:
                continue
            visited.add(target)
            binding = self.bindings.get((target, name[0]))
            if binding is not None and binding[0] < function_at:
                path = self._binding_path(target, name[0], binding[1])
                if path is None:
                    return None
                # A nomination contributes at the nearest common enclosing
                # namespace. An ordinary binding contributes at its own scope.
                depth = len(origin)
                while origin[:depth] != target[:depth]:
                    depth -= 1
                candidates.setdefault(depth, set()).add(path)
            # Transitive nominations use the original directive's scope.
            # A target reached again from an outer origin cannot rank higher.
            pending.extend(
                (origin, nominated)
                for position, nominated in self._directives.get(target, ())
                if position < function_at
            )
        heads = candidates[max(candidates)] if candidates else set()
        if len(heads) != 1:
            return None
        # Qualified lookup cannot fall back if the winning prefix lacks a tail.
        return self._resolve_path(name[1:], function_at, next(iter(heads)))

    def _binding_path(
        self, scope: tuple[str, ...], part: str, target_id: str | None
    ) -> tuple[str, ...] | None:
        if target_id is not None:
            return self._paths_by_id.get(target_id)
        return (*scope, part)

    def _resolve_path(
        self, name: tuple[str, ...], function_at: int, scope: tuple[str, ...] = ()
    ) -> tuple[str, ...] | None:
        for part in name:
            # A class alias used as a qualifier looks up members in the
            # designated class. Keep a terminal alias as its own declaration.
            if (record_id := self._record_ids_by_qualifier.get(scope)) is not None:
                record = self._paths_by_id.get(record_id)
                if record is None or record not in self._record_members:
                    return None
                scope = record
            if scope in self._record_members:
                path = self._lookup_class_member(((scope, False),), part, function_at)
            elif self.opaque.get(scope, function_at) < function_at:
                path = self._lookup_qualified_member(scope, part, function_at)
            else:
                binding = self.bindings.get((scope, part))
                if binding is None or binding[0] >= function_at:
                    return None
                path = self._binding_path(scope, part, binding[1])
            if path is None:
                return None
            scope = path
        return scope

    def _lookup_class_member(
        self, roots: tuple[BaseLink, ...], part: str, function_at: int
    ) -> NamePath | None:
        """Find a shared declaration or a declaration that hides virtual bases."""
        pending = [base for base, _ in roots]
        visited: set[NamePath] = set()
        candidates: dict[NamePath, tuple[int, NamePath]] = {}
        while pending:
            record = pending.pop()
            if record in visited:
                continue
            visited.add(record)
            member = self._record_members[record].get(part)
            if member is not None and member[0] < function_at:
                position, target = member
                if target is None:
                    return None
                candidates[record] = (position, target)
                # A direct declaration ends this branch's search into bases.
                continue
            # An injected class name or an incomplete base graph cannot
            # establish that this branch contributes no candidate.
            bases = self._class_bases.get(record)
            if part == record[-1] or bases is None or bases[0] >= function_at:
                return None
            pending.extend(base for base, _ in bases[1])
        targets = {target for _, target in candidates.values()}
        if len(targets) < 2:
            return next(iter(targets), None)
        return self._dominant_class_member(roots, candidates)

    def _dominant_class_member(
        self,
        roots: tuple[BaseLink, ...],
        candidates: dict[NamePath, tuple[int, NamePath]],
    ) -> NamePath | None:
        # A class's bases precede its definition. The only possible single
        # dominating origin is therefore the latest candidate declaration.
        winner = max(candidates, key=lambda origin: candidates[origin][0])
        virtual_ancestors = self._virtual_ancestors(winner)
        if not virtual_ancestors:
            return None
        pending = [
            (base, is_virtual and base in virtual_ancestors)
            for base, is_virtual in roots
        ]
        visited: set[tuple[NamePath, bool]] = set()
        while pending:
            record, shared = pending.pop()
            if (record, shared) in visited:
                continue
            visited.add((record, shared))
            if record in candidates:
                if record != winner and not shared:
                    return None
                continue
            # The first traversal resolved each branch. Once a path enters
            # a shared virtual ancestor of the winner, all its descendants
            # along base edges are also base subobjects of the winner.
            pending.extend(
                (base, shared or (is_virtual and base in virtual_ancestors))
                for base, is_virtual in self._class_bases[record][1]
            )
        return candidates[winner][1]

    def _virtual_ancestors(self, record: NamePath) -> set[NamePath]:
        pending = [record]
        visited: set[NamePath] = set()
        ancestors: set[NamePath] = set()
        while pending:
            origin = pending.pop()
            if origin in visited:
                continue
            visited.add(origin)
            entry = self._class_bases.get(origin)
            if entry is None:
                continue
            for base, is_virtual in entry[1]:
                # A virtual edge reaches the very same subobject regardless
                # of which branch in the complete object reaches it.
                if is_virtual:
                    ancestors.add(base)
                pending.append(base)
        return ancestors

    def _lookup_qualified_member(
        self, scope: tuple[str, ...], part: str, function_at: int
    ) -> tuple[str, ...] | None:
        """Search ordinary namespace branches until each finds a binding."""
        pending: list[tuple[str, ...] | None] = [scope]
        visited: set[tuple[str, ...]] = set()
        candidate = None
        while pending:
            target = pending.pop()
            if (
                target is None
                or self._implicit_bindings.get(target, function_at) < function_at
            ):
                return None
            if target in visited:
                continue
            visited.add(target)
            binding = self.bindings.get((target, part))
            if binding is not None and binding[0] < function_at:
                path = self._binding_path(target, part, binding[1])
                if path is None or (candidate is not None and candidate != path):
                    return None
                candidate = path
                # Qualified lookup considers nominees only when this namespace
                # has no visible declaration of the requested name.
                continue
            pending.extend(
                nominated
                for position, nominated in self._directives.get(target, ())
                if position < function_at
            )
        return candidate

    def _record_binding(
        self,
        node: dict[str, Any],
        scope: LexicalScope,
        path: NamePath | None,
        position: int,
    ) -> None:
        kind = node.get("kind")
        name = node.get("name")
        if isinstance(scope, tuple):
            if kind == "FunctionDecl":
                self.namespace_functions.add(id(node))
            if kind == "UsingDirectiveDecl":
                target_id = node.get("nominatedNamespace", {}).get("id")
                target = (
                    self._paths_by_id.get(target_id)
                    if isinstance(target_id, str)
                    else None
                )
                self._directives.setdefault(scope, []).append((position, target))
                self.opaque.setdefault(scope, position)
            elif kind in {"ExportDecl", "ImportDecl"} or (
                kind == "NamespaceDecl" and (not name or node.get("isInline"))
            ):
                # These can introduce unqualified bindings without a sibling
                # declaration of that name at the point of lookup.
                self._implicit_bindings.setdefault(scope, position)
                self.opaque.setdefault(scope, position)
        elif kind == "CXXMethodDecl":
            self.method_owners[id(node)] = scope
        if kind == "UsingShadowDecl":
            target = node.get("target", {})
            if isinstance(target, dict) and isinstance(
                target_name := target.get("name"), str
            ):
                target_id = target.get("id")
                self.bindings.setdefault(
                    (scope, target_name),
                    (position, target_id if isinstance(target_id, str) else None),
                )
                if isinstance(scope, int) and path is not None:
                    target_path = (
                        self._paths_by_id.get(target_id)
                        if isinstance(target_id, str)
                        else None
                    )
                    self._record_members[path].setdefault(
                        target_name, (position, target_path)
                    )
        elif isinstance(scope, tuple) and kind != "UsingDecl" and isinstance(name, str):
            decl_id = node.get("id")
            path = (*scope, name)
            if isinstance(decl_id, str):
                if kind in _NAMED_TARGETS and not (
                    node.get("isInline") or node.get("parentDeclContextId")
                ):
                    self._paths_by_id[decl_id] = path
                elif kind == "NamespaceAliasDecl":
                    target = node.get("aliasedNamespace", {}).get("id")
                    if isinstance(target, str) and target in self._paths_by_id:
                        # Chains point to the earlier alias by its AST ID.
                        self._paths_by_id[decl_id] = self._paths_by_id[target]
            target_id = decl_id if kind == "NamespaceAliasDecl" else None
            self.bindings.setdefault((scope, name), (position, target_id))
        elif isinstance(scope, int) and path is not None and isinstance(name, str):
            member_path = None
            if kind in _NAMED_TARGETS and not node.get("parentDeclContextId"):
                member_path = (*path, name)
                if isinstance(decl_id := node.get("id"), str):
                    self._paths_by_id[decl_id] = member_path
            self._record_members[path].setdefault(name, (position, member_path))
