# SPDX-License-Identifier: Apache-2.0
"""Which private member functions code outside the library can name.

Only a class, its nested classes and its friends can name a private member
([class.access.general]). Code in a header that names one is compiled into the
consumers, wherever that header is and whatever namespace holds the code. The
consumer can also write such code itself when the class lets it: as a friend
that the library does not define, or as an explicit specialization of a member
template or of a friend template ([temp.expl.spec]).

:func:`collect_private_access` answers for each private member function that has
a linkage name. ``None`` means that a consumer can name it, or that this is not
excluded. Otherwise the value lists the friends that the headers leave
undefined: the member is closed as long as the library defines them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from ....model.inline_reach import FRIEND_CLASS
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .context import undecorated_symbol
from .tree_index import shared_tree_index

__all__ = ["collect_private_access"]

_Node = dict[str, Any]

_RECORDS = frozenset(
    {
        "CXXRecordDecl",
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    }
)
_FUNCTIONS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)
_TEMPLATES = frozenset({"FunctionTemplateDecl", "ClassTemplateDecl", "VarTemplateDecl"})
_SCOPES = _RECORDS | {"NamespaceDecl"}
_BODIES = frozenset({"CompoundStmt", "CXXTryStmt"})
#: An operand of these is not evaluated, so it needs no definition.
_UNEVALUATED = frozenset({"UnaryExprOrTypeTraitExpr", "CXXNoexceptExpr"})
#: Where a node names a declaration by its ID.
_NAMED = ("referencedDecl", "decl", "target", "foundReferencedDecl")
#: The keys of a node that names something; a ``UsingDecl`` does by its own name.
_REFERENCES = frozenset({*_NAMED, "referencedMemberDecl", "lookups", "member"})


def _children(node: _Node) -> list[_Node]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


class _Class:
    """What one class, over all its declarations, lets in."""

    def __init__(self) -> None:
        self.complete = False
        #: A member template, which a consumer can specialize.
        self.specializable = False
        #: A friend that is a template, a specialization or a parameter.
        self.any_friend = False
        self.nested: set[str] = set()
        #: Friend functions by linkage name, and friend classes.
        self.functions: set[str] = set()
        self.friends: set[str] = set()


class _Declarations:
    """The classes and functions of the tree, by name and by ID."""

    def __init__(self) -> None:
        self.classes: dict[str, _Class] = {}
        #: The private member functions: linkage name -> class and name.
        self.private: dict[str, tuple[str, str]] = {}
        self.in_template: set[str] = set()
        #: Function ID -> linkage name, or the full name without one.
        self.keys: dict[str, str] = {}
        self.previous: dict[str, str] = {}
        #: The IDs of private member functions, and what has a body.
        self.private_ids: set[str] = set()
        self.defined: set[str] = set()

    def key(self, ident: object) -> str | None:
        while isinstance(ident, str) and ident not in self.keys:
            ident = self.previous.get(ident)
        return self.keys[ident] if isinstance(ident, str) else None

    def _friend(self, owner: _Class, node: _Node) -> None:
        spelled = node.get("type")
        if isinstance(spelled, dict):
            name = spelled.get("desugaredQualType") or spelled.get("qualType") or ""
            name = name.split(" ")[-1].removeprefix("::")
            if not name or "<" in str(spelled):
                owner.any_friend = True
            owner.friends.add(name)
            return
        for child in _children(node):
            mangled = child.get("mangledName")
            if child.get("kind") in _FUNCTIONS and isinstance(mangled, str):
                owner.functions.add(undecorated_symbol(child))
            else:
                owner.any_friend = True

    def _member(self, name: str, node: _Node, access: str, template: bool) -> None:
        owner = self.classes[name]
        kind, leaf = node.get("kind"), node.get("name")
        if kind == "FriendDecl":
            self._friend(owner, node)
        elif kind in _TEMPLATES:
            owner.specializable = True
        elif kind in _RECORDS and isinstance(leaf, str) and not node.get("isImplicit"):
            owner.nested.add(f"{name}::{leaf}")
        elif kind == "CXXMethodDecl" and access == "private":
            ident, mangled = node.get("id"), node.get("mangledName")
            if isinstance(ident, str):
                self.private_ids.add(ident)
            if isinstance(mangled, str) and not node.get("isImplicit"):
                mangled = undecorated_symbol(node)
                self.private[mangled] = name, str(leaf)
                if template:
                    self.in_template.add(mangled)

    def _function(self, node: _Node, scope: tuple[str, ...]) -> None:
        ident, leaf = node.get("id"), node.get("name")
        if not isinstance(ident, str):
            return
        if isinstance(previous := node.get("previousDecl"), str):
            self.previous[ident] = previous
            if previous in self.private_ids:
                self.private_ids.add(ident)
        mangled = undecorated_symbol(node)
        self.keys[ident] = mangled or "::".join((*scope, str(leaf)))
        if mangled and any(child.get("kind") in _BODIES for child in _children(node)):
            self.defined.add(mangled)

    def read(self, root: _Node) -> None:
        """Index every class and function that is not local to a function."""
        names: dict[str, tuple[str, ...]] = {}
        pending: list[tuple[_Node, tuple[str, ...], bool]] = [(root, (), False)]
        while pending:
            node, scope, template = pending.pop()
            kind, leaf = node.get("kind"), node.get("name")
            if isinstance(parent := node.get("parentDeclContextId"), str):
                scope = names.get(parent, scope)
            if kind in _FUNCTIONS:
                self._function(node, scope)
                continue
            if kind in _TEMPLATES:
                template = True
            elif kind in _SCOPES:
                if isinstance(leaf, str) and leaf:
                    scope = (*scope, leaf)
                if isinstance(ident := node.get("id"), str):
                    names[ident] = scope
                if kind != "NamespaceDecl":
                    template = template or kind != "CXXRecordDecl"
                    self._record(node, "::".join(scope), template)
            elif kind not in ("TranslationUnitDecl", "LinkageSpecDecl", "FriendDecl"):
                continue
            pending += [(c, scope, template) for c in reversed(_children(node))]

    def _record(self, node: _Node, name: str, template: bool) -> None:
        owner = self.classes.setdefault(name, _Class())
        if not node.get("completeDefinition"):
            return
        owner.complete = True
        access = "private" if node.get("tagUsed") == "class" else "public"
        for child in _children(node):
            if child.get("kind") == "AccessSpecDecl":
                access = child.get("access", access)
            self._member(name, child, access, template)

    def grantees(self, name: str) -> tuple[str, ...] | None:
        """Who can name the private members of class *name* besides the headers;
        ``None`` when a consumer can be one of them."""
        found: set[str] = set()
        seen = {name}
        pending = [name]
        while pending:
            owner = self.classes.get(current := pending.pop())
            own = current == name or current.startswith(f"{name}::")
            if owner is None or owner.specializable or (own and owner.any_friend):
                return None
            if not owner.complete:
                # A nested class is the library's own to define.
                if not own:
                    found.add(FRIEND_CLASS + current)
                continue
            # A friend's friends get nothing, but its nested classes do.
            fresh = set(owner.nested)
            if own:
                fresh |= owner.friends
                found |= owner.functions - self.defined
            pending += sorted(fresh - seen)
            seen |= fresh
        return tuple(sorted(found))


def _uses(
    root: _Node, known: _Declarations, is_dependency: Callable[[str], bool]
) -> Iterator[tuple[str | None, str, bool]]:
    """``(body, name, resolved)`` for each name that the library's headers use.

    *body* is the private member function whose code uses it, if any. A name that
    only an instantiation resolves is its last component."""
    dependency: dict[str, bool] = {}
    tree = shared_tree_index(root)
    names_nothing = _REFERENCES.isdisjoint
    #: position -> the private body around the node, and whether it is evaluated
    placed: dict[int, tuple[str | None, bool]] = {-1: (None, True)}
    for position, node in enumerate(tree.nodes):
        if names_nothing(node) and node.get("kind") != "UsingDecl":
            continue
        names = list(_names(node, known))
        if not names:
            continue
        # Up to the nearest node already placed, then back down: each node is
        # placed once however deep the expression.
        above = [position]
        while (at := tree.parents[above[-1]]) not in placed:
            above.append(at)
        body, evaluated = placed[at]
        for at in reversed(above):
            around = tree.nodes[at]
            kind = around.get("kind")
            evaluated = evaluated and kind not in _UNEVALUATED
            if kind in _FUNCTIONS and around.get("id") in known.private_ids:
                body = known.key(around.get("id"))
            placed[at] = (body, evaluated)
        if not evaluated:
            continue
        file = tree.file_at(position, _loc_file)
        if (skipped := dependency.get(file)) is None:
            skipped = dependency[file] = bool(file) and is_dependency(file)
        if not skipped:
            for name, resolved in names:
                yield body, name, resolved


def _names(node: _Node, known: _Declarations) -> Iterator[tuple[str, bool]]:
    """``(name, resolved)`` for each name that *node* itself uses."""
    referenced: list[object] = [node.get("referencedMemberDecl")]
    named = [node.get(key) for key in _NAMED]
    named += node.get("lookups") or ()
    referenced += [d.get("id") for d in named if isinstance(d, dict)]
    for ident in referenced:
        if (key := known.key(ident)) is not None:
            yield key, True
    if isinstance(leaf := node.get("member"), str):
        yield leaf, False
    elif node.get("kind") == "UsingDecl" and isinstance(leaf := node.get("name"), str):
        yield leaf.rpartition("::")[2], False


def collect_private_access(
    root: _Node, is_dependency: Callable[[str], bool]
) -> dict[str, tuple[str, ...] | None]:
    """See the module docstring."""
    known = _Declarations()
    known.read(root)
    if not known.private:
        return {}
    owners = {owner for owner, _ in known.private.values()}
    grants = {name: known.grantees(name) for name in owners}
    if all(grant is None for grant in grants.values()):
        return dict.fromkeys(sorted(known.private))
    used: set[str] = set()
    leaves: set[str] = set()
    within: dict[str, list[tuple[str, bool]]] = {}
    for body, name, resolved in _uses(root, known, is_dependency):
        if body is None:
            (used if resolved else leaves).add(name)
        elif body != name:
            within.setdefault(body, []).append((name, resolved))

    def is_used(key: str) -> bool:
        owner, leaf = known.private.get(key) or (None, key.rpartition("::")[2])
        # Uninstantiated code names the member of the pattern.
        in_pattern = key in known.in_template and f"{owner}::{leaf}" in used
        return key in used or in_pattern or leaf in leaves

    # A private body reaches a consumer only when other code there calls it.
    while ready := [body for body in within if is_used(body)]:
        for body in ready:
            for name, resolved in within.pop(body):
                (used if resolved else leaves).add(name)
    return {
        symbol: None if is_used(symbol) else grants[owner]
        for symbol, (owner, _) in sorted(known.private.items())
    }
