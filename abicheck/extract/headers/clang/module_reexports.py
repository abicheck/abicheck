# SPDX-License-Identifier: Apache-2.0
"""Recover direct module re-exports from compiler-observed import declarations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import build_public_set, classify_origin
from ..backend_protocol import HeaderParseRequest
from .module_exports import primary_interface
from .module_import_targets import IMPORT_TARGETS, direct_imports

_IMPORT = re.compile(
    rb"(export\s+)?import(?=\s|:)\s*(?::\s*)?[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*\s*;"
)


def _spelled_export(node: dict[str, Any], source: bytes) -> bool | None:
    begin = node.get("range", {}).get("begin", {})
    if "spellingLoc" in begin or "expansionLoc" in begin:
        return None
    start = begin.get("offset")
    if type(start) is not int or not 0 <= start < len(source):
        return None
    # The literal directive supplies the export token. Clang supplies the
    # destination, including names with expansion beyond the JSON range.
    match = _IMPORT.match(source, start)
    return None if match is None else match[1] is not None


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

    resolved = root.get(IMPORT_TARGETS, {})
    for node, exported in direct_imports(root):
        loc = node.get("loc", {})
        file = loc.get("expansionLoc", loc).get("file")
        if not isinstance(file, str):
            # Without the source location we cannot assign this import.
            for module in rows:
                rows[module] = None
            break
        observed = interfaces.get(Path(file).resolve())
        if observed is None:
            continue
        module, source = observed
        targets = rows[module]
        if source is None or targets is None:
            continue
        spelled = _spelled_export(node, source)
        target = resolved.get(node.get("id"))
        if spelled is None or target is None:
            rows[module] = None
        elif exported or spelled:
            targets.add(target)
    return {
        module: None if targets is None else tuple(sorted(targets))
        for module, targets in rows.items()
    }
