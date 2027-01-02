# SPDX-License-Identifier: Apache-2.0
"""Collect the declarations public inline and template bodies reach
(ADR-049's 2026-12-12 amendment; fact :class:`~abicheck.model.inline_reach.InlineReach`).

One walk over the clang ``-ast-dump=json`` tree the header backend already
produced; no extra compiler run.

*Roots* are the bodies written in a public header for a declaration outside
any internal namespace (``detail``/``impl``/``internal``...): an inline
function, an in-class member definition, a function template or a member of
a class template. Every consumer that uses such a declaration compiles its
body. A root's references are followed transitively through other bodies
written in headers, whatever their namespace or header, because a consumer
compiles those too. A body that no root reaches is not followed, so an
internal entity referenced only from internal code or from a private header
stays out.

Traversal follows declaration identity, never a bare name: each
declaration is keyed by the first declaration of its redeclaration chain
(``previousDecl``), so a public overload never pulls in the body of a
same-named private overload. A reference is read from the compiler's own
resolution where the AST carries one: ``DeclRefExpr``/``MemberExpr``
declaration IDs, the candidate set of an ``UnresolvedLookupExpr``
(``detail::apply<T>(v)``), a conversion function, and the class a
``CXXConstructExpr`` builds (its constructor and destructor). A body includes
a constructor's member initializers. A default argument, a default member
initializer and the initializer of a header's variable are read like a body: the
consumer evaluates them. A reference the language does not
odr-use (``nonOdrUseReason``; the operand of ``sizeof``/``alignof``/
``noexcept``) creates no linkage dependency and is not recorded.

Clang's JSON omits the qualifier of a dependent reference
(``DependentScopeDeclRefExpr``, ``CXXDependentScopeMemberExpr``) and the
name of an ``UnresolvedMemberExpr``, so for those the reference's spelling
is read from the header at the recorded source range and looked up from the
enclosing scopes outwards against the declarations the same AST holds. A
member called through an explicit object is looked up in the object's own
record type. A spelling that names no declaration is recorded as
unresolved, never dropped, except a member access through an object whose
type depends on a template parameter (``v.size()``, ``T& v``), which names
no library entity until a consumer picks the type.

A reached declaration the compiler gave a linkage name (``mangledName``: a
concrete function, the selected overload or instantiation, a variable or
variable-template specialization) is recorded by that name, so an uncalled
overload of the same name stays out. A declaration without one (a template,
a member of a class template) is recorded by its family name.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....model.inline_reach import InlineReach
from ....model.name_decoration.itanium_structors import sibling_spellings
from ....model.symbol_ownership import DEFAULT_INTERNAL_NAMESPACES
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .context import undecorated_symbol
from .initializer_nodes import destructor_subobjects, initializer_nodes
from .skipped_subtree import file_after_children
from .tree_index import shared_tree_index

__all__ = ["collect_inline_reach"]

_Node = dict[str, Any]

_FUNCTIONS = frozenset(
    {
        "FunctionDecl",
        "CXXMethodDecl",
        "CXXConstructorDecl",
        "CXXDestructorDecl",
        "CXXConversionDecl",
    }
)
_RECORDS = frozenset(
    {
        "CXXRecordDecl",
        "RecordDecl",
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    }
)
_VARIABLES = frozenset({"VarDecl", "VarTemplateSpecializationDecl"})
_TRANSPARENT = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})
_BODIES = frozenset({"CompoundStmt", "CXXTryStmt"})
#: What the index reads, besides the children a declaration is asked for.
_INDEXED = frozenset(
    {
        *_FUNCTIONS,
        *_RECORDS,
        *_VARIABLES,
        "AccessSpecDecl",
        "ClassTemplateDecl",
        "FriendDecl",
        "FunctionTemplateDecl",
        "NamespaceDecl",
        "TypeAliasDecl",
        "TypedefDecl",
        "VarTemplateDecl",
    }
)
_TEXT_RESOLVED = frozenset(
    {
        "DependentScopeDeclRefExpr",
        "CXXDependentScopeMemberExpr",
        "UnresolvedMemberExpr",
    }
)
_CONSTRUCTS = frozenset({"CXXConstructExpr", "CXXTemporaryObjectExpr"})
#: Operator expressions; a dependent one names its operator only at
#: instantiation, through argument-dependent lookup.
_OPERATORS = frozenset({"BinaryOperator", "UnaryOperator", "CompoundAssignOperator"})
#: Expressions whose operand is not evaluated, so nothing in it is odr-used.
_UNEVALUATED = frozenset({"UnaryExprOrTypeTraitExpr", "CXXNoexceptExpr"})
_TEMPLATE_KEYWORD = re.compile(r"\btemplate\b")
_QUALIFIERS = re.compile(
    r"\b(?:const|volatile|struct|class|union|typename|enum)\b|[&*]"
)
_PATH = re.compile(r"(?:::)?[A-Za-z_~]\w*(?:::~?[A-Za-z_]\w*)*")
#: Bound on the source read for one reference; a longer range is a macro or a
#: malformed location, not a qualified name.
_MAX_SPELLING = 512


def _is_internal(name: str) -> bool:
    return any(part in DEFAULT_INTERNAL_NAMESPACES for part in name.split("::")[:-1])


def _strip_template_arguments(text: str) -> str:
    out: list[str] = []
    depth = 0
    for ch in text:
        if ch == "<":
            depth += 1
        elif ch == ">" and depth:
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _type_paths(node: _Node) -> list[str]:
    """The record paths a typed node's type spells, as written first
    (``const detail::Ops<T> &`` -> ``detail::Ops``), then desugared."""
    info = node.get("type")
    if not isinstance(info, dict):
        return []
    paths: dict[str, None] = {}  # ordered, unique
    for key in ("qualType", "desugaredQualType"):
        spelling = info.get(key)
        if isinstance(spelling, str):
            spelling = _QUALIFIERS.sub("", _strip_template_arguments(spelling)).strip()
            if _PATH.fullmatch(spelling):
                paths.setdefault(spelling)
    return list(paths)


def _last_file(passed: list[_Node], file: str) -> str:
    """The file in effect after the nodes *passed*, *file* being the one before
    them. Clang writes a file only where it changes."""
    for node in reversed(passed):
        if found := _loc_file(node, ""):
            return found
    return file


#: (file, enclosing scope, nodes) of one definition: its body and, for a
#: constructor, its member initializers.
_Body = tuple[str, tuple[str, ...], list[_Node]]


#: The owner of a friend of a class outside every namespace.
_GLOBAL = ("",)


def _named(owner: tuple[str, ...], leaf: str) -> str:
    return leaf if owner == _GLOBAL else "::".join((*owner, leaf))


def _object_paths(node: _Node) -> list[str]:
    """Recognize a non-template by-value subobject without guessing its type."""
    info = node.get("type", {})
    spelling = info.get("desugaredQualType") or info.get("qualType") or ""
    if any(char in spelling for char in "*&<>()[]"):
        return []
    return _type_paths(node)


class _Index:
    """Namespace- and class-scope declarations of the tree, by ID and name."""

    def __init__(self, root: _Node) -> None:
        self._tree = shared_tree_index(root)
        self._paths = self._tree.paths(_INDEXED)
        self.names: dict[str, str] = {}
        self.previous: dict[str, str] = {}
        self.ids_by_name: dict[str, set[str]] = {}
        self.records: set[str] = set()
        self.record_leaves: set[str] = set()
        self.alias_targets: dict[str, set[tuple[str, ...]]] = {}
        #: declaration ID -> its header / its linkage name
        self.files: dict[str, str] = {}
        self.mangled: dict[str, str] = {}
        #: function template -> the function declarations it holds
        self.patterns: dict[str, list[str]] = {}
        self.bodies: dict[str, list[_Body]] = {}
        self.subobjects: dict[str, tuple[list[_Node], list[_Node]]] = {}
        self.record_destructors: dict[str, set[str]] = {}
        #: Constructors whose own definition decides whether a consumer runs the
        #: class's default member initializers.
        self.initializers: list[tuple[str, _Body]] = []

    def canonical(self, ident: str) -> str:
        seen = set()
        while ident in self.previous and ident not in seen:
            seen.add(ident)
            ident = self.previous[ident]
        return ident

    def add(self, node: _Node, name: str, file: str) -> str | None:
        ident = node.get("id")
        if not isinstance(ident, str):
            return None
        self.names[ident] = name
        if isinstance(prev := node.get("previousDecl"), str):
            self.previous[ident] = prev
        self.ids_by_name.setdefault(name, set()).add(ident)
        if file:
            self.files[ident] = file
        if isinstance(mangled := node.get("mangledName"), str) and mangled:
            self.mangled[ident] = undecorated_symbol(node)
        return ident

    def _friend(self, position: int, scope: tuple[str, ...]) -> None:
        """A friend function defined in the class is a member of the enclosing
        namespace, and its body looks names up in the class first."""
        owner = scope
        while owner and "::".join(owner) in self.records:
            owner = owner[:-1]
        for at in self._paths.children(position):
            child = self._tree.nodes[at]
            templated = child.get("kind") == "FunctionTemplateDecl"
            inner = ast_inner(child) if templated else [child]
            defined = any(
                isinstance(part, dict) and part.get("kind") in _BODIES
                for function in inner
                if isinstance(function, dict) and function.get("kind") in _FUNCTIONS
                for part in ast_inner(function)
            )
            if defined:
                self.walk(at, scope, owner or _GLOBAL)

    def _member_initializers(
        self, node: _Node, scope: tuple[str, ...], file: str
    ) -> None:
        """Default member initializers run in the constructors a consumer
        compiles: one with a body in a header, or one the compiler defines."""
        children = [c for c in ast_inner(node) if isinstance(c, dict)]
        values = [
            value
            for child in children
            if child.get("kind") == "FieldDecl" and child.get("hasInClassInitializer")
            for value in initializer_nodes(child)
        ]
        if not values:
            return
        body = (file, scope, values)
        declared = [
            child
            for child in children
            if child.get("kind") == "CXXConstructorDecl" and not child.get("isImplicit")
        ]
        written = [c for c in declared if not c.get("explicitlyDefaulted")]
        if len(written) == len(declared) > 0:
            self.initializers += [(str(c.get("id")), body) for c in written]
        elif isinstance(ident := node.get("id"), str):
            self.bodies.setdefault(ident, []).append(body)

    def walk(
        self,
        position: int = 0,
        scope: tuple[str, ...] = (),
        owned: tuple[str, ...] = (),
    ) -> None:
        """Index the node at *position*; *owned* replaces *scope* in the name of
        a friend."""
        node = self._tree.nodes[position]
        file = self._tree.file_at(position, _loc_file)
        kind = node.get("kind")
        leaf = node.get("name")
        if node.get("isImplicit") and kind in _RECORDS:
            return
        parent = node.get("parentDeclContextId")
        if isinstance(parent, str) and parent in self.names:
            scope = tuple(self.names[parent].split("::"))
        if kind == "NamespaceDecl":
            inner = (*scope, leaf) if isinstance(leaf, str) and leaf else scope
            self.add(node, "::".join(inner), file)
            self._children(position, inner)
            return
        if kind in _RECORDS or kind == "ClassTemplateDecl":
            if not isinstance(leaf, str) or not leaf:
                return
            name = "::".join((*scope, leaf))
            self.add(node, name, file)
            self.records.add(name)
            self.record_leaves.add(leaf)
            inner = scope if kind == "ClassTemplateDecl" else (*scope, leaf)
            if kind == "CXXRecordDecl" and node.get("completeDefinition"):
                self._member_initializers(node, inner, file)
                self._record_definition(position, inner, file)
            else:
                self._children(position, inner)
            return
        if kind == "FunctionTemplateDecl" and isinstance(leaf, str):
            ident = self.add(node, _named(owned or scope, leaf), file)
            if ident is not None:
                self.patterns[ident] = [
                    c["id"]
                    for c in ast_inner(node)
                    if isinstance(c, dict)
                    and c.get("kind") in _FUNCTIONS
                    and isinstance(c.get("id"), str)
                ]
            self._children(position, scope, owned)
            return
        if kind == "FriendDecl":
            self._friend(position, scope)
            return
        if kind in _FUNCTIONS and isinstance(leaf, str):
            ident = self.add(node, _named(owned or scope, leaf), file)
            nodes: list[_Node] = []
            defaults: list[_Node] = []
            if kind == "CXXDestructorDecl" and ident is not None:
                owner = "::".join(scope)
                self.record_destructors.setdefault(owner, set()).add(ident)
            for child in ast_inner(node):
                if not isinstance(child, dict):
                    continue
                if (
                    child.get("kind") in _BODIES
                    or child.get("kind") == "CXXCtorInitializer"
                ):
                    nodes.append(child)
                elif child.get("kind") == "ParmVarDecl":
                    # A call that omits the argument evaluates it.
                    defaults += initializer_nodes(child)
            if ident is not None and defaults:
                self.bodies.setdefault(ident, []).append((file, scope, defaults))
            if ident is not None and any(n.get("kind") in _BODIES for n in nodes):
                self.bodies.setdefault(ident, []).append((file, scope, nodes))
            return
        if kind in {"TypeAliasDecl", "TypedefDecl"} and isinstance(leaf, str):
            name = "::".join((*scope, leaf))
            self.alias_targets.setdefault(name, set()).add(tuple(_type_paths(node)))
        if kind in _VARIABLES and isinstance(leaf, str):
            ident = self.add(node, "::".join((*scope, leaf)), file)
            if ident is not None and (initializer := initializer_nodes(node)):
                self.bodies.setdefault(ident, []).append((file, scope, initializer))
        elif kind == "VarTemplateDecl" and isinstance(leaf, str):
            self.add(node, "::".join((*scope, leaf)), file)
            self._children(position, scope)
        elif kind in _TRANSPARENT:
            self._children(position, scope)

    def _record_definition(
        self, position: int, scope: tuple[str, ...], record_file: str
    ) -> None:
        node = self._tree.nodes[position]
        bases, fields = destructor_subobjects(node)
        if not (bases or fields):
            self._children(position, scope)
            return
        access = "private" if node.get("tagUsed") == "class" else "public"
        for at in self._paths.children(position):
            child = self._tree.nodes[at]
            kind = child.get("kind")
            if kind == "AccessSpecDecl":
                access = child.get("access", access)
            if kind == "CXXDestructorDecl" and (
                child.get("isImplicit") or access == "public"
            ):
                ident = child.get("id")
                if isinstance(ident, str) and not child.get("explicitlyDeleted"):
                    if child.get("explicitlyDefaulted") == "default":
                        self.bodies.setdefault(ident, []).append(
                            (_loc_file(child, record_file), scope, [])
                        )
                        self.subobjects[ident] = (bases, fields)
                    elif any(
                        c.get("kind") in _BODIES
                        for c in ast_inner(child)
                        if isinstance(c, dict)
                    ):
                        self.subobjects[ident] = (bases, fields)
            self.walk(at, scope)

    def _children(
        self, position: int, scope: tuple[str, ...], owned: tuple[str, ...] = ()
    ) -> None:
        for child in self._paths.children(position):
            self.walk(child, scope, owned)

    def finish(self) -> None:
        """Key every body and template by its redeclaration chain's first
        declaration, the identity every reference resolves to."""
        bodies: dict[str, list[_Body]] = {}
        for ident, found in self.bodies.items():
            bodies.setdefault(self.canonical(ident), []).extend(found)
        self.bodies = bodies
        for ident, body in self.initializers:
            if (chain := self.canonical(ident)) in bodies:
                bodies[chain].append(body)
        self.subobjects = {
            self.canonical(ident): subobjects
            for ident, subobjects in self.subobjects.items()
        }
        patterns: dict[str, list[str]] = {}
        for ident, inner in self.patterns.items():
            patterns.setdefault(self.canonical(ident), []).extend(
                self.canonical(i) for i in inner
            )
        self.patterns = patterns
        # A chain can start at a declaration this index does not hold (a
        # friend declaration, a block-scope one); its name comes from any
        # indexed member of the chain.
        self.chain_names: dict[str, str] = {}
        for ident, name in self.names.items():
            self.chain_names.setdefault(self.canonical(ident), name)
        #: chain -> its linkage name, and the headers declaring its members
        self.chain_mangled: dict[str, str] = {}
        for ident, mangled in self.mangled.items():
            self.chain_mangled.setdefault(self.canonical(ident), mangled)
        self.chain_files: dict[str, set[str]] = {}
        for ident, file in self.files.items():
            self.chain_files.setdefault(self.canonical(ident), set()).add(file)


class _SourceReader:
    def __init__(self, read: Callable[[str], bytes | None]) -> None:
        self._read = read
        self._cache: dict[str, bytes | None] = {}

    def spelling(self, node: _Node, file: str) -> str | None:
        rng = node.get("range")
        if not isinstance(rng, dict):
            return None
        begin, end = rng.get("begin", {}), rng.get("end", {})
        start, stop, width = begin.get("offset"), end.get("offset"), end.get("tokLen")
        if not (type(start) is int and type(stop) is int and type(width) is int):
            return None
        stop += width
        if not file or stop <= start or stop - start > _MAX_SPELLING:
            return None
        if file not in self._cache:
            try:
                self._cache[file] = self._read(file)
            except OSError:
                self._cache[file] = None
        data = self._cache[file]
        if data is None or stop > len(data):
            return None
        return data[start:stop].decode("utf-8", errors="replace")


def _read_file(path: str) -> bytes | None:
    return Path(path).read_bytes()


def _is_std(path: str) -> bool:
    return path.startswith(("std::", "::std::"))


class _Collector:
    def __init__(self, index: _Index, source: _SourceReader) -> None:
        self.index = index
        self.source = source
        self.unresolved: set[str] = set()

    def lookup(self, path: str, scope: tuple[str, ...]) -> str | None:
        known = self.index.ids_by_name
        if path.startswith("::"):
            return path[2:] if path[2:] in known else None
        for depth in range(len(scope), -1, -1):
            candidate = "::".join((*scope[:depth], path))
            if candidate in known:
                return candidate
        return None

    def adl(
        self,
        name: str,
        operands: list[_Node],
        scope: tuple[str, ...],
        *,
        operator: bool = False,
    ) -> set[str]:
        """The *name*s lookup at instantiation can find for *operands* whose
        type is a library record: a function of the record's namespace
        (argument-dependent lookup) and, for an *operator*, a member of the
        left operand's record (only the left operand is the receiver)."""
        found: set[str] = set()
        for position, operand in enumerate(operands):
            record = self._record(_type_paths(operand), scope)
            if record is None:
                continue
            namespace = record.rpartition("::")[0]
            candidates = [f"{namespace}::{name}" if namespace else name]
            if operator and position == 0:
                candidates.append(f"{record}::{name}")
            found.update(c for c in candidates if c in self.index.ids_by_name)
        return found

    def _record(self, paths: list[str], scope: tuple[str, ...]) -> str | None:
        for path in paths:
            record = self.lookup(path, scope)
            if record in self.index.records:
                return record
        return None

    def _qualified_alias_member(self, path: str, scope: tuple[str, ...]) -> str | None:
        owner, separator, member = path.rpartition("::")
        if not separator or not owner:
            return None
        aliases = self.index.alias_targets
        scopes = (
            ((),)
            if owner.startswith("::")
            else (scope[:depth] for depth in range(len(scope), -1, -1))
        )
        for enclosing in scopes:
            alias = "::".join((*enclosing, owner.removeprefix("::")))
            if alias in self.index.records:
                break
            if alias in aliases:
                # Multiple flattened specializations can declare the same
                # alias. Require one record owner across the recorded targets.
                declaring_scope = tuple(alias.split("::")[:-1])
                records = {
                    self._record(list(paths), declaring_scope)
                    for paths in aliases[alias]
                }
                if len(records) == 1 and (record := next(iter(records))) is not None:
                    candidate = f"{record}::{member}"
                    if candidate in self.index.ids_by_name:
                        return candidate
                break
        return None

    def _receiver(self, node: _Node, scope: tuple[str, ...]) -> str | None:
        """The record an explicit object's type names; ``""`` when the type
        depends on a template parameter (``<dependent type>``, a bare ``T``
        no record of the tree is named), ``None`` when it names an unknown
        record."""
        objects = [c for c in ast_inner(node) if isinstance(c, dict)]
        if not objects:
            return None
        paths = _type_paths(objects[0])
        record = self._record(paths, scope)
        if record is not None:
            return record
        leaves = self.index.record_leaves
        if not paths or all("::" not in p and p not in leaves for p in paths):
            return ""
        return None

    def _by_spelling(
        self, node: _Node, file: str, scope: tuple[str, ...]
    ) -> str | None:
        text = self.source.spelling(node, file)
        if text is None:
            self.unresolved.add(
                f"<source unavailable> {node.get('member') or ''}".strip()
            )
            return None
        flat = _strip_template_arguments(_TEMPLATE_KEYWORD.sub(" ", text))
        flat = re.sub(r"\s+", "", flat)
        base = ""
        for arrow in ("->", "."):
            if arrow in flat:
                base, _, flat = flat.rpartition(arrow)
                break
        if base not in ("", "this", "(*this)"):
            record = self._receiver(node, scope)
            if record == "":
                # A member of a type the consumer picks, which can be the class
                # that the body belongs to.
                own = "::".join((*scope, flat))
                member = "::".join(scope) in self.index.records
                return own if member and own in self.index.ids_by_name else None
            if record is not None and (f"{record}::{flat}" in self.index.ids_by_name):
                return f"{record}::{flat}"
            self.unresolved.add(text)
            return None
        if not _PATH.fullmatch(flat):
            self.unresolved.add(text)
            return None
        resolved = self.lookup(flat, scope) or self._qualified_alias_member(flat, scope)
        if resolved is None and not _is_std(flat):
            self.unresolved.add(text)
        return resolved

    def references(self, body: _Body) -> set[str]:
        """The declaration IDs *body* odr-uses."""
        start, scope, nodes = body
        found: set[str] = set()
        index = self.index
        by_name = index.ids_by_name

        def take(ident: object) -> None:
            if isinstance(ident, str):
                chain = index.canonical(ident)
                if chain in index.chain_names:
                    found.add(chain)

        def take_name(name: str | None) -> None:
            if name is not None:
                found.update(index.canonical(i) for i in by_name.get(name, ()))

        # Only a name read from the source needs the file, so it is looked up
        # there, in the nodes passed since it was last known.
        file = start
        passed: list[_Node] = []
        pending = list(reversed(nodes))
        while pending:
            node = pending.pop()
            passed.append(node)
            kind = node.get("kind")
            if kind in _UNEVALUATED:
                file = file_after_children(node, _last_file(passed, file), _loc_file)
                passed.clear()
                continue
            if not node.get("nonOdrUseReason"):
                ref = node.get("referencedDecl")
                if isinstance(ref, dict):
                    take(ref.get("id"))
                take(node.get("referencedMemberDecl"))
            conversion = node.get("conversionFunc")
            if isinstance(conversion, dict):
                take(conversion.get("id"))
            temporary_dtor = node.get("dtor")
            if kind == "CXXBindTemporaryExpr" and isinstance(temporary_dtor, dict):
                take(temporary_dtor.get("id"))
            children = [c for c in ast_inner(node) if isinstance(c, dict)]
            if (
                kind in _OPERATORS
                and node.get("type", {}).get("qualType") == "<dependent type>"
                and isinstance(opcode := node.get("opcode"), str)
            ):
                for name in self.adl(
                    f"operator{opcode}", children, scope, operator=True
                ):
                    take_name(name)
            elif (
                kind in ("CallExpr", "CXXOperatorCallExpr")
                and children
                and children[0].get("kind") == "UnresolvedLookupExpr"
                and (children[0].get("usesADL") or not children[0].get("lookups"))
                and isinstance(callee := children[0].get("name"), str)
            ):
                # Ordinary candidates are taken below; argument-dependent
                # lookup adds the operands' namespaces.
                for name in self.adl(
                    callee,
                    children[1:],
                    scope,
                    operator=kind == "CXXOperatorCallExpr",
                ):
                    take_name(name)
            if kind == "UnresolvedLookupExpr":
                lookups = node.get("lookups") or ()
                for candidate in lookups:
                    if isinstance(candidate, dict):
                        take(candidate.get("id"))
                if not lookups and isinstance(leaf := node.get("name"), str):
                    # An ADL-only call: the candidates are chosen per consumer.
                    take_name(self.lookup(leaf, scope))
            elif kind in _TEXT_RESOLVED:
                file = _last_file(passed, file)
                passed.clear()
                take_name(self._by_spelling(node, file, scope))
            elif kind in _CONSTRUCTS and (
                record := self._record(_type_paths(node), scope)
            ):
                if record:
                    leaf = record.rsplit("::", 1)[-1]
                    take_name(f"{record}::{leaf}")
                    if node.get("constructionKind", "complete") == "complete":
                        take_name(f"{record}::~{leaf}")
            pending.extend(reversed(children))
        return found

    def destroyed_subobjects(self, ident: str) -> tuple[set[str], set[str]]:
        """Resolve complete member and base destructor targets separately."""
        index = self.index
        subobjects = index.subobjects.get(ident)
        if subobjects is None:
            return set(), set()
        bases, fields = subobjects
        scope = tuple(index.chain_names[ident].split("::")[:-1])

        def resolve(nodes: list[_Node]) -> set[str]:
            result: set[str] = set()
            for node in nodes:
                record = self._record(_object_paths(node), scope)
                if record is None:
                    continue
                chains = {
                    index.canonical(target)
                    for target in index.record_destructors.get(record, ())
                }
                if len(chains) == 1:
                    result.update(chains)
            return result

        return resolve(fields), resolve(bases)


def _skipped_target(name: str) -> bool:
    return _is_std(name) or name.split("::")[-1].startswith("__")


def collect_inline_reach(
    root: _Node,
    is_public_header: Callable[[str], bool],
    is_dependency_header: Callable[[str], bool],
    *,
    read_source: Callable[[str], bytes | None] = _read_file,
) -> InlineReach:
    """The entities the public headers' inline and template bodies reach.

    *is_public_header* selects the roots; *is_dependency_header* drops a
    reached target declared by a toolchain or dependency header (never one
    of the library's own headers, wherever they are installed).
    """
    index = _Index(root)
    index.walk()
    index.finish()
    collector = _Collector(index, _SourceReader(read_source))

    names = index.chain_names

    def root_of(ident: str) -> bool:
        name = names.get(ident)
        return (
            name is not None
            and not _is_internal(name)
            and any(
                file and is_public_header(file) for file, _, _ in index.bodies[ident]
            )
        )

    roots = sorted((names[i], i) for i in index.bodies if root_of(i))
    reached: dict[str, str] = {}
    symbols: dict[str, str] = {}
    enqueued = {ident for _, ident in roots}
    queue = deque((ident, name) for name, ident in roots)
    while queue:
        ident, root_name = queue.popleft()
        targets, base_targets = collector.destroyed_subobjects(ident)
        for body in index.bodies.get(ident, ()):
            targets |= collector.references(body)
        for target in sorted(targets | base_targets, key=lambda t: (names[t], t)):
            name = names[target]
            if _skipped_target(name):
                continue
            # The target's own declarations decide, never a same-named
            # overload's: an overload a dependency header declares is not
            # the library's.
            files = index.chain_files.get(target, set())
            if files and all(is_dependency_header(f) for f in sorted(files)):
                continue
            mangled = index.chain_mangled.get(target)
            if target in base_targets:
                for base_symbol in sibling_spellings(mangled or "", only=("D2",)):
                    symbols.setdefault(base_symbol, root_name)
            if target in targets:
                if mangled is not None:
                    symbols.setdefault(mangled, root_name)
                else:
                    reached.setdefault(name, root_name)
            for nxt in (target, *index.patterns.get(target, ())):
                if nxt not in enqueued and nxt in index.bodies:
                    enqueued.add(nxt)
                    queue.append((nxt, root_name))
    return InlineReach(
        reached=dict(sorted(reached.items())),
        unresolved=tuple(sorted(collector.unresolved)),
        symbols=dict(sorted(symbols.items())),
    )
