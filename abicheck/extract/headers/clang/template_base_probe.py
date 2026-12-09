# SPDX-License-Identifier: Apache-2.0
"""Ask Clang for bounded witnesses of public templates with dependent bases."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....deadline import remaining as remaining_scan_budget
from ....dumper_clang import _ClangAstParser
from ....model.vocabulary import ScopeOrigin
from ... import cache_dep_manifest
from ...declaration_provenance import build_public_set, classify_origin
from ..ast_config import clang_aggregate_text
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .instantiated_bases import WITNESSED_PATTERNS
from .record_reexports import record_reexports
from .specialization_arguments import _SAFE_NONTYPE_INT_TYPES

log = logging.getLogger(__name__)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*")
_FORWARD_BASE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*<([^<>]*)>")
_TEMPLATE_PARAMETERS = {
    "TemplateTypeParmDecl",
    "TemplateTemplateParmDecl",
    "NonTypeTemplateParmDecl",
}
_MAX_NAMESPACES = 2
_MAX_WITNESSES = 4
_MAX_OUTPUT_BYTES = 16 << 20

_Node = dict[str, Any]
_Site = tuple[str, int]


def _namespace_declarations(
    root: _Node,
) -> tuple[dict[str, list[_Node]], dict[str, set[_Site]]]:
    declarations: dict[str, list[_Node]] = defaultdict(list)
    locations: dict[str, set[_Site]] = defaultdict(set)

    def walk(node: _Node, scope: str | None, file: str) -> str:
        file = _loc_file(node, file)
        kind, leaf = node.get("kind"), node.get("name")
        if scope is not None and kind == "NamespaceDecl" and isinstance(leaf, str):
            scope = f"{scope}::{leaf}" if scope else leaf
            loc = node.get("loc", {})
            if file and type(offset := loc.get("offset")) is int:
                locations[scope].add((file, offset))
        elif scope is not None and kind in (
            "ClassTemplateDecl",
            "ClassTemplatePartialSpecializationDecl",
        ):
            declarations[scope].append(node)
            scope = None
        elif kind not in ("TranslationUnitDecl", "LinkageSpecDecl"):
            scope = None
        for child in ast_inner(node):
            if isinstance(child, dict):
                file = walk(child, scope, file)
        return file

    walk(root, "", "")
    return declarations, locations


def _sample_arguments(template: _Node) -> dict[str, str]:
    arguments: dict[str, str] = {}
    for node in ast_inner(template):
        kind = node.get("kind")
        if kind not in _TEMPLATE_PARAMETERS:
            continue
        name = node.get("name")
        if not isinstance(name, str) or node.get("isParameterPack"):
            return {}
        if kind == "TemplateTypeParmDecl":
            arguments[name] = "int"
        elif (
            kind == "NonTypeTemplateParmDecl"
            and (
                (info := node.get("type", {})).get("desugaredQualType")
                or info.get("qualType")
            )
            in _SAFE_NONTYPE_INT_TYPES
        ):
            arguments[name] = "2"
        else:
            return {}
    return arguments


def _candidate(template: _Node, partials: set[str]) -> str | None:
    # Prefer the already-observed instances in the ordinary AST. This pass is
    # restricted to direct, same-namespace forwarding into a partial family.
    children = ast_inner(template)
    if any(
        n.get("kind") == "ClassTemplateSpecializationDecl"
        and n.get("completeDefinition")
        for n in children
    ):
        return None
    args = _sample_arguments(template)
    if not args:
        return None
    for child in children:
        if child.get("kind") != "CXXRecordDecl":
            continue
        for base in child.get("bases", ()):
            spelling = base.get("type", {}).get("qualType", "")
            match = _FORWARD_BASE.fullmatch(spelling)
            if (
                match
                and match[1] in partials
                and all(slot.strip() in args for slot in match[2].split(","))
            ):
                return ", ".join(args.values())
    return None


def _probe_names(
    root: _Node,
    header_roots: tuple[str, ...],
) -> tuple[dict[str, list[tuple[str, str]]], dict[str, set[_Site]]]:
    files: list[str] = []
    dirs: list[str] = []
    for path in header_roots:
        (dirs if Path(path).is_dir() else files).append(path)
    headers, directories, known = build_public_set(files, dirs)
    if not known:
        return {}, {}
    exports = record_reexports(
        root,
        lambda file: (
            classify_origin(file, headers, directories, have_public_set=True)
            is ScopeOrigin.PUBLIC_HEADER
        ),
    )
    targets = {
        target: alias
        for alias, target in exports.items()
        if _NAME.fullmatch(alias) and _NAME.fullmatch(target)
    }
    if not targets:
        return {}, {}
    declarations, locations = _namespace_declarations(root)
    probes: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for scope, nodes in sorted(declarations.items()):
        if not scope or not _NAME.fullmatch(scope) or not locations[scope]:
            continue
        partials = {
            n["name"]
            for n in nodes
            if n.get("kind") == "ClassTemplatePartialSpecializationDecl"
            and n.get("name")
        }
        if not partials:
            continue
        for n in nodes:
            target = f"{scope}::{n.get('name', '')}"
            if n.get("kind") != "ClassTemplateDecl" or target not in targets:
                continue
            if len(probes.get(scope, ())) == _MAX_WITNESSES:
                break
            if args := _candidate(n, partials):
                probes[scope].append((target, f"::{targets.pop(target)}<{args}>"))
        if len(probes) >= _MAX_NAMESPACES:
            break
    return probes, locations


def _scoped_probe_ast(output: Path, scope: str, sites: set[_Site]) -> _Node:
    """Restore an already-verified namespace around Clang's filtered JSON roots."""
    text = output.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    offset = 0
    names = scope.split("::")
    blocks = []
    while offset < len(text):
        # Clang appends a newline between consecutive AST roots.
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if offset == len(text):
            break
        node, offset = decoder.raw_decode(text, offset)
        if not isinstance(node, dict) or node.get("kind") != "NamespaceDecl":
            continue
        loc = node.get("loc", {})
        if (
            node.get("name") == names[-1]
            and (loc.get("file"), loc.get("offset")) in sites
        ):
            blocks.append(node)
    for parent in reversed(names[:-1]):
        blocks = [{"kind": "NamespaceDecl", "name": parent, "inner": blocks}]
    return {"kind": "TranslationUnitDecl", "inner": blocks}


def record_template_base_witnesses(
    root: _Node,
    headers: list[Path],
    header_roots: tuple[str, ...],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
) -> None:
    """Sample simple public templates without adding probe declarations to a dump."""
    if WITNESSED_PATTERNS in root:
        return
    probes, locations = _probe_names(root, header_roots)
    if not probes:
        return
    selected: dict[str, tuple[str, ...]] = {}
    for scope, samples in probes.items():
        remaining = remaining_scan_budget()
        timeout = 12.0 if remaining is None else min(12.0, remaining / 2)
        if timeout < 0.5:
            cache_dep_manifest.note_uncacheable()
            break
        outputs: list[Path] = []
        try:
            with tempfile.TemporaryDirectory(prefix="abicheck-base-pattern-") as work:
                source = Path(work) / "probe.hpp"
                source.write_text(
                    clang_aggregate_text(headers)
                    + "".join(
                        f'static_assert(sizeof({spelling}) > 0, "complete type");\n'
                        for _, spelling in samples
                    ),
                    encoding="utf-8",
                )
                argv = command(source)
                argv[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", scope]
                result = run_ast(argv, timeout=timeout, on_created=outputs.append)
                if result.returncode != 0 or not outputs:
                    continue
                if outputs[-1].stat().st_size > _MAX_OUTPUT_BYTES:
                    continue
                probe = _scoped_probe_ast(outputs[-1], scope, locations[scope])
                if not cache_dep_manifest.verify(manifest):
                    cache_dep_manifest.note_uncacheable()
                    return
                parser = _ClangAstParser(probe, set(), set())
                targets = {target for target, _ in samples}
                for record in parser.parse_types():
                    key = record.qualified_name or record.name
                    if key in targets and record.instantiated_base_patterns:
                        selected[key] = record.instantiated_base_patterns
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            cache_dep_manifest.note_uncacheable()
            log.debug("Template base witness unavailable: %s", exc)
        finally:
            for output in outputs:
                output.unlink(missing_ok=True)
    if selected:
        root[WITNESSED_PATTERNS] = selected
