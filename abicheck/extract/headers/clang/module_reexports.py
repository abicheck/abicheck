# SPDX-License-Identifier: Apache-2.0
"""Recover direct module re-exports from compiler-observed import declarations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import build_public_set, classify_origin
from ..backend_protocol import HeaderParseRequest
from .ast_inner import ast_inner
from .module_exports import primary_interface

_IMPORT = re.compile(
    rb"(export\s+)?import(?=\s|:)\s*((?::\s*)?([A-Za-z_]\w*)(?:\s*\.\s*[A-Za-z_]\w*)*)\s*;"
)


def _edge(node: dict[str, Any], source: bytes) -> tuple[str, bool] | None:
    span = node.get("range", {})
    begin, end = span.get("begin", {}), span.get("end", {})
    if any("spellingLoc" in loc or "expansionLoc" in loc for loc in (begin, end)):
        return None
    start, stop, size = begin.get("offset"), end.get("offset"), end.get("tokLen")
    if not all(type(value) is int for value in (start, stop, size)):
        return None
    limit = stop + size
    if not (0 <= start <= stop < limit <= len(source)):
        return None
    # Clang's ImportDecl can end at the first component of a dotted name.
    # Require a complete literal directive beginning at the compiler's token.
    match = _IMPORT.match(source, start)
    if match is None or limit not in (match.end(3), match.end(2), match.end()):
        return None
    return b"".join(match[2].split()).decode("ascii"), match[1] is not None


def collect_module_reexports(
    root: dict[str, Any],
    request: HeaderParseRequest,
) -> dict[str, tuple[str, ...] | None] | None:
    """An empty tuple is observed absence; unsupported syntax is unknown."""
    candidates = {
        path: name for path in request.headers if (name := primary_interface(path))
    }
    if not candidates or root.get("kind") != "TranslationUnitDecl":
        return None
    public_headers, public_dirs, have_public_set = build_public_set(
        request.public_header_paths, request.public_dir_paths
    )
    interfaces: dict[Path, tuple[str, bytes | None]] = {}
    for path, module in candidates.items():
        path = path.resolve()
        if (
            classify_origin(
                str(path), public_headers, public_dirs, have_public_set=have_public_set
            )
            is not ScopeOrigin.PUBLIC_HEADER
        ):
            continue
        try:
            source = path.read_bytes()
        except OSError:
            source = None
        interfaces[path] = module, source
    if not interfaces:
        return None

    rows: dict[str, set[str] | None] = {
        module: set() if source is not None else None
        for module, source in interfaces.values()
    }

    def visit(node: dict[str, Any], exported: bool = False) -> None:
        kind = node.get("kind")
        if kind in {"TranslationUnitDecl", "ExportDecl"}:
            for child in ast_inner(node):
                if isinstance(child, dict):
                    visit(child, exported or kind == "ExportDecl")
        if kind != "ImportDecl" or node.get("isImplicit"):
            return
        loc = node.get("loc", {})
        file = loc.get("expansionLoc", loc).get("file")
        if not isinstance(file, str):
            # Without the source location we cannot assign this import.
            for module in rows:
                rows[module] = None
            return
        observed = interfaces.get(Path(file).resolve())
        if observed is None:
            return
        module, source = observed
        targets = rows[module]
        if source is None or targets is None:
            return
        edge = _edge(node, source)
        if edge is None:
            rows[module] = None
        elif exported or edge[1]:
            target = edge[0]
            targets.add(f"{module}{target}" if target.startswith(":") else target)

    visit(root)
    return {
        module: None if targets is None else tuple(sorted(targets))
        for module, targets in rows.items()
    }
