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

A reference is read from the compiler's own resolution where the AST
carries one: ``DeclRefExpr``/``MemberExpr`` declaration IDs, the candidate
set of an ``UnresolvedLookupExpr`` (``detail::apply<T>(v)``), a conversion
function, and the class a ``CXXConstructExpr`` builds (its constructor and
destructor). Clang's JSON omits the qualifier of a dependent reference
(``DependentScopeDeclRefExpr``, ``CXXDependentScopeMemberExpr``) and the
name of an ``UnresolvedMemberExpr``, so for those the reference's spelling
is read from the header at the recorded source range and looked up from the
enclosing scopes outwards against the declarations the same AST holds. A
spelling that names no such declaration is recorded as unresolved, never
dropped, except a member access through an object whose type is a template
parameter (``v.size()``), which names no library entity until a consumer
picks the type.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....model.inline_reach import InlineReach
from ....model.symbol_ownership import DEFAULT_INTERNAL_NAMESPACES
from ..std_reexports import _loc_file
from .ast_inner import ast_inner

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
_TRANSPARENT = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})
_BODIES = frozenset({"CompoundStmt", "CXXTryStmt"})
_TEXT_RESOLVED = frozenset(
    {
        "DependentScopeDeclRefExpr",
        "CXXDependentScopeMemberExpr",
        "UnresolvedMemberExpr",
    }
)
_CONSTRUCTS = frozenset({"CXXConstructExpr", "CXXTemporaryObjectExpr"})
_TEMPLATE_KEYWORD = re.compile(r"\btemplate\b")
_QUALIFIERS = re.compile(r"\b(?:const|volatile|struct|class|union|typename)\b")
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


def _record_spelling(node: _Node) -> str | None:
    info = node.get("type", {})
    spelling = info.get("desugaredQualType") or info.get("qualType")
    if not isinstance(spelling, str):
        return None
    spelling = _QUALIFIERS.sub("", _strip_template_arguments(spelling)).strip()
    return spelling if _PATH.fullmatch(spelling) else None


def _advance(node: _Node, file: str, *, own: bool = True) -> str:
    """The file clang's location encoding names after *node*'s subtree:
    a file is written only where it changes, so a skipped subtree must
    still be read for it."""
    stack = (
        [node] if own else [c for c in reversed(ast_inner(node)) if isinstance(c, dict)]
    )
    while stack:
        current = stack.pop()
        file = _loc_file(current, file)
        stack.extend(c for c in reversed(ast_inner(current)) if isinstance(c, dict))
    return file


class _Index:
    """Namespace- and class-scope declarations of the tree, by ID and name."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}
        self.known: set[str] = set()
        self.records: set[str] = set()
        self.files: dict[str, str] = {}
        #: (owner name, file, enclosing scope, body node)
        self.bodies: list[tuple[str, str, tuple[str, ...], _Node]] = []

    def add(self, ident: object, name: str, file: str) -> None:
        if isinstance(ident, str):
            self.names[ident] = name
        self.known.add(name)
        if file:
            self.files.setdefault(name, file)

    def walk(self, node: _Node, scope: tuple[str, ...], file: str) -> str:
        file = _loc_file(node, file)
        kind = node.get("kind")
        leaf = node.get("name")
        if node.get("isImplicit") and kind in _RECORDS:
            return _advance(node, file)
        parent = node.get("parentDeclContextId")
        if isinstance(parent, str) and parent in self.names:
            scope = tuple(self.names[parent].split("::"))
        if kind == "NamespaceDecl":
            inner = (*scope, leaf) if isinstance(leaf, str) and leaf else scope
            self.add(node.get("id"), "::".join(inner), file)
            return self._children(node, inner, file)
        if kind in _RECORDS or kind == "ClassTemplateDecl":
            if not isinstance(leaf, str) or not leaf:
                return _advance(node, file)
            name = "::".join((*scope, leaf))
            self.add(node.get("id"), name, file)
            self.records.add(name)
            inner = scope if kind == "ClassTemplateDecl" else (*scope, leaf)
            return self._children(node, inner, file)
        if kind == "FunctionTemplateDecl" and isinstance(leaf, str):
            self.add(node.get("id"), "::".join((*scope, leaf)), file)
            return self._children(node, scope, file)
        if kind in _FUNCTIONS and isinstance(leaf, str):
            name = "::".join((*scope, leaf))
            self.add(node.get("id"), name, file)
            for child in ast_inner(node):
                if not isinstance(child, dict):
                    continue
                if child.get("kind") in _BODIES:
                    self.bodies.append((name, file, scope, child))
                file = _advance(child, file)
            return file
        if kind == "VarDecl" and isinstance(leaf, str):
            self.add(node.get("id"), "::".join((*scope, leaf)), file)
        elif kind in _TRANSPARENT:
            return self._children(node, scope, file)
        return _advance(node, file, own=False)

    def _children(self, node: _Node, scope: tuple[str, ...], file: str) -> str:
        for child in ast_inner(node):
            if isinstance(child, dict):
                file = self.walk(child, scope, file)
        return file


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


class _Collector:
    def __init__(self, index: _Index, source: _SourceReader) -> None:
        self.index = index
        self.source = source
        self.unresolved: set[str] = set()

    def lookup(self, path: str, scope: tuple[str, ...]) -> str | None:
        if path.startswith("::"):
            return path[2:] if path[2:] in self.index.known else None
        for depth in range(len(scope), -1, -1):
            candidate = "::".join((*scope[:depth], path))
            if candidate in self.index.known:
                return candidate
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
            # A member of an object the consumer's template argument types.
            return None
        if not _PATH.fullmatch(flat):
            self.unresolved.add(text)
            return None
        resolved = self.lookup(flat, scope)
        if resolved is None and not flat.startswith(("std::", "::std::")):
            self.unresolved.add(text)
        return resolved

    def references(self, body: _Node, file: str, scope: tuple[str, ...]) -> set[str]:
        found: set[str] = set()
        names = self.index.names

        def take(ident: object) -> None:
            if isinstance(ident, str) and (name := names.get(ident)):
                found.add(name)

        def walk(node: _Node, file: str) -> str:
            file = _loc_file(node, file)
            kind = node.get("kind")
            ref = node.get("referencedDecl")
            if isinstance(ref, dict):
                take(ref.get("id"))
            take(node.get("referencedMemberDecl"))
            conversion = node.get("conversionFunc")
            if isinstance(conversion, dict):
                take(conversion.get("id"))
            if kind == "UnresolvedLookupExpr":
                lookups = node.get("lookups") or ()
                for candidate in lookups:
                    if isinstance(candidate, dict):
                        take(candidate.get("id"))
                if not lookups and isinstance(leaf := node.get("name"), str):
                    # An ADL-only call: the candidates are chosen per consumer.
                    if (resolved := self.lookup(leaf, scope)) is not None:
                        found.add(resolved)
            elif kind in _TEXT_RESOLVED:
                if (resolved := self._by_spelling(node, file, scope)) is not None:
                    found.add(resolved)
            elif kind in _CONSTRUCTS and (record := _record_spelling(node)):
                resolved = self.lookup(record, scope)
                if resolved in self.index.records:
                    leaf = resolved.rsplit("::", 1)[-1]
                    found.update((f"{resolved}::{leaf}", f"{resolved}::~{leaf}"))
            for child in ast_inner(node):
                if isinstance(child, dict):
                    file = walk(child, file)
            return file

        walk(body, file)
        return found


def collect_inline_reach(
    root: _Node,
    is_public_header: Callable[[str], bool],
    is_system_header: Callable[[str], bool],
    *,
    read_source: Callable[[str], bytes | None] = _read_file,
) -> InlineReach:
    """The entities the public headers' inline and template bodies reach."""
    index = _Index()
    index.walk(root, (), "")
    collector = _Collector(index, _SourceReader(read_source))
    bodies_by_name: dict[str, list[tuple[str, tuple[str, ...], _Node]]] = defaultdict(
        list
    )
    for name, file, scope, body in index.bodies:
        bodies_by_name[name].append((file, scope, body))

    reached: dict[str, str] = {}
    followed: set[str] = set()
    queue: list[tuple[str, str]] = sorted(
        (name, name)
        for name, file, _, _ in index.bodies
        if file and is_public_header(file) and not _is_internal(name)
    )
    while queue:
        name, root_name = queue.pop(0)
        if name in followed:
            continue
        followed.add(name)
        for file, scope, body in bodies_by_name.get(name, ()):
            for target in sorted(collector.references(body, file, scope)):
                if target.startswith("std::") or target.split("::")[-1].startswith(
                    "__"
                ):
                    continue
                decl_file = index.files.get(target, "")
                if decl_file and is_system_header(decl_file):
                    continue
                reached.setdefault(target, root_name)
                if target not in followed and target in bodies_by_name:
                    queue.append((target, root_name))
    return InlineReach(
        reached=dict(sorted(reached.items())),
        unresolved=tuple(sorted(collector.unresolved)),
    )
