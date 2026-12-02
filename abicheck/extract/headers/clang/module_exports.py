# SPDX-License-Identifier: Apache-2.0
"""Read direct C-linkage declarations in a named primary module interface."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ....model.declarations import Function
from .ast_inner import ast_inner

_INTERFACE_SUFFIXES = {".cppm", ".ixx", ".mpp", ".cxxm", ".ccm", ".c++m"}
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
_DIRECTIVE = re.compile(r"[ \t]*#[ \t]*([a-z]+)(?=[ \t]|$)", re.ASCII)
_LITERAL_INCLUDE = re.compile(
    rf'[ \t]*#[ \t]*include[ \t]+(?:"[^"\\\r\n]+"|<[^>\\\r\n]+>){_LINE_TRIVIA}'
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
    if file.suffix not in _INTERFACE_SUFFIXES:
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


def stamp_module_exports(root: Any, functions: Iterable[Function]) -> None:
    """Retain import visibility independently of the same function's ELF symbol."""
    if not isinstance(root, dict):
        return
    candidates = {fn.mangled: fn for fn in functions if fn.is_extern_c}
    if not candidates:
        return
    modules: dict[str, str | None] = {}
    declarations: dict[str, dict[str, bool]] = {}
    indirect_exports: set[str] = set()

    def module_of(node: dict[str, Any]) -> str | None:
        loc = node.get("loc")
        path = loc.get("file") if isinstance(loc, dict) else None
        if not isinstance(path, str):
            return None
        if path not in modules:
            modules[path] = primary_interface(Path(path))
        return modules[path]

    def visit(node: dict[str, Any], exported: bool) -> None:
        kind = node.get("kind")
        if kind == "FunctionDecl" and node.get("isHidden") is True:
            name = node.get("mangledName")
            if (
                isinstance(name, str)
                and name in candidates
                and (module := module_of(node)) is not None
            ):
                observed = declarations.setdefault(name, {})
                observed[module] = observed.get(module, False) or exported
        elif exported and kind in {
            "UsingDecl",
            "UsingShadowDecl",
            "UsingDirectiveDecl",
            "ImportDecl",
        }:
            if (module := module_of(node)) is not None:
                indirect_exports.add(module)
        elif kind in {"TranslationUnitDecl", "ExportDecl", "LinkageSpecDecl"} or (
            kind == "NamespaceDecl" and node.get("name")
        ):
            for child in ast_inner(node):
                if isinstance(child, dict):
                    visit(child, exported or kind == "ExportDecl")

    visit(root, False)
    for name, observed in declarations.items():
        if len(observed) == 1:
            ((module, exported),) = observed.items()
            if exported or module not in indirect_exports:
                candidates[name].module_export = module, exported
