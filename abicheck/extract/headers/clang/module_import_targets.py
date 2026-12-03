# SPDX-License-Identifier: Apache-2.0
"""Join Clang's resolved import names to source locations in its JSON AST."""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text, clang_module_input
from .ast_inner import ast_inner
from .module_exports import primary_interface

IMPORT_TARGETS = "_abicheck_module_import_targets"
_NAME = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
_TEXT_IMPORT = re.compile(
    rf"^(?:[| ]{{2}})*(?:\|-|`-)ImportDecl 0x[0-9a-f]+ "
    rf"<([^,>]+)[^>]*> [^<>]+ in ({_NAME}) ({_NAME}(?::{_NAME})?)\s*$",
    re.ASCII,
)
log = logging.getLogger(__name__)


def direct_imports(
    node: dict[str, Any], exported: bool = False
) -> Iterator[tuple[dict[str, Any], bool]]:
    kind = node.get("kind")
    if kind == "ImportDecl" and not node.get("isImplicit"):
        yield node, exported
    elif kind in {"TranslationUnitDecl", "ExportDecl"}:
        for child in ast_inner(node):
            if isinstance(child, dict):
                yield from direct_imports(child, exported or kind == "ExportDecl")


def _resolved_targets(
    source: Path,
    module: str,
    imports: list[tuple[str, str, str]],
    lines: Iterable[str],
) -> dict[str, str]:
    records = [match for line in lines if (match := _TEXT_IMPORT.fullmatch(line))]
    if len(records) != len(imports):
        return {}
    # The JSON and text runs use distinct AST IDs. Match the entire ordered
    # list, checking all location components Clang prints for each record.
    resolved: dict[str, str] = {}
    for (row, column, node_id), match in zip(imports, records, strict=True):
        location, owner, target = match.groups()
        if owner != module:
            return {}
        if location not in (f"col:{column}", f"line:{row}:{column}"):
            file, separator, position = location.rpartition(f":{row}:{column}")
            if not separator or position or Path(file).resolve() != source:
                return {}
        resolved[node_id] = target
    return resolved


def record_import_targets(
    root: object,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
) -> None:
    """Read named imports only when Clang observed them in a primary interface."""
    if not isinstance(root, dict) or root.get("kind") != "TranslationUnitDecl":
        return
    root.pop(IMPORT_TARGETS, None)
    nodes = [node for node, _ in direct_imports(root)]
    if not nodes:
        return
    interfaces = [(h.resolve(), m) for h in headers if (m := primary_interface(h))]
    if len(interfaces) != 1:
        return
    [(source, module)] = interfaces
    imports = []
    for node in nodes:
        loc = node.get("loc", {})
        file, row, column = loc.get("file"), loc.get("line"), loc.get("col")
        node_id = node.get("id")
        if (
            not isinstance(file, str)
            or Path(file).resolve() != source
            or type(row) is not int
            or type(column) is not int
            or not isinstance(node_id, str)
        ):
            return
        imports.append((str(row), str(column), node_id))
    outputs: list[Path] = []
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-module-imports-") as work:
            input_path = clang_module_input(headers)
            if input_path is None:
                input_path = Path(work) / "aggregate.hpp"
                input_path.write_text(clang_aggregate_text(headers), encoding="utf-8")
            cmd = [
                "-ast-dump" if tok == "-ast-dump=json" else tok
                for tok in command(input_path)
            ]
            result = run_ast(cmd, timeout=120, on_created=outputs.append)
            if (
                result.returncode != 0
                or not outputs
                or not cache_dep_manifest.verify(manifest)
            ):
                raise ValueError("No stable Clang text AST for module imports")
            with outputs[-1].open(encoding="utf-8", errors="replace") as lines:
                root[IMPORT_TARGETS] = _resolved_targets(source, module, imports, lines)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("Module import targets unavailable: %s", exc)
    finally:
        for output in outputs:
            output.unlink(missing_ok=True)
