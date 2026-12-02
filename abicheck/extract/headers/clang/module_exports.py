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
_INTERFACE = re.compile(
    r"\s*export\s+module\s+([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*)\s*;", re.ASCII
)
_INCLUDE_ONLY_GLOBAL_FRAGMENT = re.compile(
    r"\s*module[ \t]*;[ \t]*\r?\n"
    r'(?:[ \t]*(?:#[ \t]*include[ \t]+(?:"[^"\\\r\n]+"|<[^>\\\r\n]+>)[ \t]*)?\r?\n)*'
)


def primary_interface(file: Path) -> str | None:
    if file.suffix not in _INTERFACE_SUFFIXES:
        return None
    try:
        with file.open(encoding="utf-8-sig") as stream:
            text = stream.read(4096)
    except (OSError, UnicodeError):
        return None
    # Literal includes cannot conditionally skip the module declaration in this
    # file. Leave other preprocessing forms unobserved.
    fragment = _INCLUDE_ONLY_GLOBAL_FRAGMENT.match(text)
    match = _INTERFACE.match(text, fragment.end() if fragment else 0)
    return "".join(match[1].split()) if match else None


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
        elif kind in {"TranslationUnitDecl", "ExportDecl", "LinkageSpecDecl"}:
            for child in ast_inner(node):
                if isinstance(child, dict):
                    visit(child, exported or kind == "ExportDecl")

    visit(root, False)
    for name, observed in declarations.items():
        if len(observed) == 1:
            ((module, exported),) = observed.items()
            if exported or module not in indirect_exports:
                candidates[name].module_export = module, exported
