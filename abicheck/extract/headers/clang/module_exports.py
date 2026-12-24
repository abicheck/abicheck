# SPDX-License-Identifier: Apache-2.0
"""Read what a named primary module interface exports to its importers."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ....model.declarations import Function
from ..ast_config import MODULE_INTERFACE_SUFFIXES
from .ast_inner import ast_inner
from .context import node_file, undecorated_symbol

#: ``{key: {module: exported}}``.
_Rows = dict[str, dict[str, bool]]

_NAMED = {
    "CXXRecordDecl",
    "ClassTemplateDecl",
    "ConceptDecl",
    "EnumDecl",
    "FunctionTemplateDecl",
    "TypeAliasDecl",
    "TypeAliasTemplateDecl",
    "TypedefDecl",
    "VarDecl",
    "VarTemplateDecl",
}
_INDIRECT = {"UsingDecl", "UsingShadowDecl", "UsingDirectiveDecl", "ImportDecl"}
_OPEN = {"TranslationUnitDecl", "ExportDecl", "LinkageSpecDecl"}

# Recognize literal attribute brackets with an argument-free token list.
# Clang supplies declaration evidence and handles expansion inside the list.
_INTERFACE = re.compile(
    r"\s*export\s+module\s+([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*)\s*"
    r"(?:\[\s*\[[\w\s,:]*\]\s*\]\s*)*;",
    re.ASCII,
)
_LINE_BLOCK_COMMENT = r"/\*(?:[^*\n]|\*(?!/))*\*/"
_INLINE_GAP = rf"(?:[ \t\f\v]|{_LINE_BLOCK_COMMENT})*"
_LINE_TRIVIA = rf"{_INLINE_GAP}(?://[^\n]*)?"
_COMMENT_ONLY = re.compile(_LINE_TRIVIA)
_LINE_DIRECTIVE = re.compile(
    rf"{_INLINE_GAP}#{_INLINE_GAP}line(?=[ \t\f\v]|/\*){_INLINE_GAP}[0-9]+"
    rf'(?:{_INLINE_GAP}"[^"\\\r\n]*")?{_LINE_TRIVIA}'
)
_LEADING_PREAMBLE = re.compile(rf"(?:(?:{_LINE_TRIVIA}|{_LINE_DIRECTIVE.pattern})\n)+")
_GLOBAL_FRAGMENT = re.compile(rf"{_INLINE_GAP}module{_INLINE_GAP};{_LINE_TRIVIA}\n")
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*([a-z]+)\b", re.ASCII)
_LITERAL_INCLUDE = re.compile(
    rf'[ \t]*#[ \t]*include[ \t]*(?:"[^"\\\r\n]+"|<[^>\\\r\n]+>){_LINE_TRIVIA}'
)
_OPEN_CONDITIONAL = {"if", "ifdef", "ifndef"}
_CONTINUE_CONDITIONAL = {"elif", "elifdef", "elifndef", "else"}
_UNSAFE_DIRECTIVE = re.compile(r'\\|/\*|\?\?/|R"')
_LINE_SPLICE = re.compile(r"(?:\\|\?\?/)[ \t\f\v]*\n")


def _after_global_fragment(text: str, offset: int) -> int | None:
    """Skip a directive-only preamble before an unconditional declaration."""
    depth = 0
    for line in text[offset:].split("\n"):
        if (
            not line.strip()
            or _COMMENT_ONLY.fullmatch(line)
            or _LINE_DIRECTIVE.fullmatch(line)
        ):
            offset += len(line) + 1
            continue
        match = _DIRECTIVE.match(line)
        if match is None:
            return offset if depth == 0 else None
        # A splice, raw string, or comment can span the presumed declaration.
        if _UNSAFE_DIRECTIVE.search(line) and _LITERAL_INCLUDE.fullmatch(line) is None:
            return None
        directive = match[1]
        if directive in _OPEN_CONDITIONAL:
            depth += 1
        elif directive == "endif" and depth:
            depth -= 1
        elif directive not in {"include", "define", "undef"} and not (
            depth and directive in _CONTINUE_CONDITIONAL
        ):
            return None
        offset += len(line) + 1
    return None


def primary_interface(file: Path) -> str | None:
    """Recognize the primary declaration in the physical interface file."""
    if file.suffix.lower() not in MODULE_INTERFACE_SUFFIXES:
        return None
    try:
        with file.open(encoding="utf-8-sig") as stream:
            text = stream.read(4096)
    except (OSError, UnicodeError):
        return None
    # Included files cannot open or close a conditional in this file. The AST
    # supplies visibility, and the literal module declaration must be outside
    # any conditional group in the source preamble.
    preamble = _LEADING_PREAMBLE.match(text)
    offset = preamble.end() if preamble else 0
    fragment = _GLOBAL_FRAGMENT.match(text, offset)
    start = _after_global_fragment(text, fragment.end()) if fragment else offset
    match = None if start is None else _INTERFACE.match(text, start)
    # A splice can extend a comment past the physical line we matched.
    if not match or _LINE_SPLICE.search(text, 0, match.end()):
        return None
    return "".join(match[1].split())


def _scope_name(scope: tuple[str, ...], name: str) -> str:
    return "::".join((*scope, name))


def _visibility(root: Any) -> tuple[_Rows, _Rows]:
    """``{key: {module: exported}}`` of the functions (by symbol) and of the
    other declarations (by qualified name) in primary module interfaces.

    A module that re-exports a name through a using-declaration, a
    using-directive or an import can show it to importers by another path, so
    nothing in it is recorded as *not* exported.
    """
    modules: dict[str, str | None] = {}
    functions: _Rows = {}
    names: _Rows = {}
    indirect: set[str] = set()

    def module_of(file: str) -> str | None:
        if file not in modules:
            modules[file] = primary_interface(Path(file)) if file else None
        return modules[file]

    def record(rows: _Rows, key: str, file: str, exported: bool) -> None:
        if (module := module_of(file)) is not None:
            states = rows.setdefault(key, {})
            states[module] = states.get(module, False) or exported

    def visit(node: Any, scope: tuple[str, ...], file: str, exported: bool) -> str:
        if not isinstance(node, dict):
            return file
        file = node_file(node, file)
        kind, name = node.get("kind"), node.get("name")
        named = isinstance(name, str) and bool(name)
        if kind == "FunctionDecl":
            symbol = undecorated_symbol(node)
            if node.get("isHidden") is True and symbol:
                record(functions, symbol, file, exported)
        elif kind in _NAMED:
            if named and not node.get("isImplicit"):
                record(names, _scope_name(scope, str(name)), file, exported)
        elif exported and kind in _INDIRECT:
            if (module := module_of(file)) is not None:
                indirect.add(module)
        elif kind in _OPEN or (kind == "NamespaceDecl" and named):
            if kind == "NamespaceDecl":
                scope = (*scope, str(name))
            for child in ast_inner(node):
                file = visit(child, scope, file, exported or kind == "ExportDecl")
            return file
        # Clang writes a file only where it changes, so nested nodes count too.
        stack = list(reversed(ast_inner(node)))
        while stack:
            child = stack.pop()
            if isinstance(child, dict):
                file = node_file(child, file)
                stack.extend(reversed(ast_inner(child)))
        return file

    # Clang names a file where it first appears, so an interface shows up here.
    if isinstance(root, dict) and any(
        isinstance(node, dict)
        and Path(node_file(node, "")).suffix.lower() in MODULE_INTERFACE_SUFFIXES
        for node in ast_inner(root)
    ):
        visit(root, (), "", False)
    for rows in (functions, names):
        for key, states in list(rows.items()):
            if len(states) != 1 or any(
                not exported and module in indirect
                for module, exported in states.items()
            ):
                del rows[key]
    return functions, names


def stamp_module_exports(root: Any, functions: Iterable[Function]) -> None:
    """Retain import visibility independently of the same function's ELF symbol."""
    symbols = _visibility(root)[0]
    for fn in functions:
        for module, exported in symbols.get(fn.mangled, {}).items():
            fn.module_export = module, exported


def module_export_rows(root: Any) -> dict[str, tuple[str, bool]]:
    """``{qualified name: (module, exported)}`` of the types, aliases,
    variables, templates and concepts a primary interface declares."""
    return {
        name: state
        for name, states in _visibility(root)[1].items()
        for state in states.items()
    }
