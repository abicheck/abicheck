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
from ....model.name_decoration.itanium_structors import (
    EMITTED_VARIANTS,
    sibling_spellings,
)
from ....model.specialization_spelling import specialized_template
from ....model.symbol_ownership import DEFAULT_INTERNAL_NAMESPACES
from ....model.vocabulary import ScopeOrigin
from ... import cache_dep_manifest
from ...declaration_provenance import (
    build_public_set,
    classify_origin,
    split_include_roots,
)
from ..ast_config import clang_aggregate_text
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .base_resolution import resolver_for
from .callable_alias_types import record_alias_target_id
from .instantiated_bases import (
    WITNESSED_BASE_MEMBERS,
    WITNESSED_PATTERNS,
    _base_alias_ids,
)
from .record_reexports import record_reexports
from .skipped_subtree import file_after_children
from .specialization_arguments import _SAFE_NONTYPE_INT_TYPES

log = logging.getLogger(__name__)
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*")
_FORWARD_BASE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*<([^<>]*)>")
_QUALIFIED_BASE = re.compile(r"([A-Za-z_]\w*(?:::[A-Za-z_]\w*)+)\s*<([^<>]+)>")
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
        if scope is None:  # nothing below is recorded
            return file_after_children(node, file, _loc_file)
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


def _default_base_candidate(template: _Node) -> bool:
    """Default type arguments select a direct public base in an internal scope."""
    children = ast_inner(template)
    parameters = [p for p in children if p.get("kind") in _TEMPLATE_PARAMETERS]
    if not parameters or not all(
        p.get("kind") == "TemplateTypeParmDecl"
        and not p.get("isParameterPack")
        and p.get("defaultArg")
        for p in parameters
    ):
        return False
    names = {p.get("name") for p in parameters}
    for record in children:
        if record.get("kind") != "CXXRecordDecl":
            continue
        for base in record.get("bases", ()):
            if base.get("access") != "public":
                continue
            spelling = base.get("type", {}).get("qualType", "")
            match = _QUALIFIED_BASE.fullmatch(spelling)
            if (
                match
                and _internal_scope(match[1])
                and all(slot.strip() in names for slot in match[2].split(","))
            ):
                return True
    return False


def _internal_scope(name: str) -> bool:
    return any(part in DEFAULT_INTERNAL_NAMESPACES for part in name.split("::")[:-1])


def _probe_names(
    root: _Node,
    header_roots: tuple[str, ...],
    include_roots: tuple[str, ...] = (),
) -> tuple[
    dict[str, list[tuple[str, str]]],
    dict[str, list[tuple[str, str]]],
    dict[str, set[_Site]],
]:
    files: list[str] = []
    dirs: list[str] = []
    for path in header_roots:
        (dirs if Path(path).is_dir() else files).append(path)
    headers, directories, known = build_public_set(files, dirs)
    if not known:
        return {}, {}, {}
    directories, _ = split_include_roots(headers, directories, list(include_roots))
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
        return {}, {}, {}
    declarations, locations = _namespace_declarations(root)
    probes: dict[str, list[tuple[str, str]]] = defaultdict(list)
    defaults: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for scope, nodes in sorted(declarations.items()):
        if not scope or not _NAME.fullmatch(scope) or not locations[scope]:
            continue
        partials = {
            n["name"]
            for n in nodes
            if n.get("kind") == "ClassTemplatePartialSpecializationDecl"
            and n.get("name")
        }
        for n in nodes:
            target = f"{scope}::{n.get('name', '')}"
            if n.get("kind") != "ClassTemplateDecl" or target not in targets:
                continue
            alias = targets[target]
            parent, _, _ = alias.rpartition("::")
            if (
                parent in locations
                and target.startswith(f"{parent}::")
                and not _internal_scope(alias)
                and (parent in defaults or len(defaults) < _MAX_NAMESPACES)
                and len(defaults.get(parent, ())) < _MAX_WITNESSES
                and _default_base_candidate(n)
            ):
                defaults[parent].append((target, f"::{alias}<>"))
            if (
                partials
                and (scope in probes or len(probes) < _MAX_NAMESPACES)
                and len(probes.get(scope, ())) < _MAX_WITNESSES
                and (args := _candidate(n, partials))
            ):
                probes[scope].append((target, f"::{targets.pop(target)}<{args}>"))
    return probes, defaults, locations


def _scoped_probe_ast(
    output: Path, scope: str, sites: set[_Site], witness: Path | None = None
) -> _Node:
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
        if node.get("name") == names[-1] and (
            (loc.get("file"), loc.get("offset")) in sites
            or (witness is not None and loc.get("file") == str(witness))
        ):
            blocks.append(node)
    for parent in reversed(names[:-1]):
        blocks = [{"kind": "NamespaceDecl", "name": parent, "inner": blocks}]
    return {"kind": "TranslationUnitDecl", "inner": blocks}


def _witness_alias(i: int) -> str:
    return f"__abicheck_default_base_{i}"


def _accessible_members(record: _Node) -> set[str]:
    access = "public" if record.get("tagUsed") == "struct" else "private"
    names: set[str] = set()
    for decl in ast_inner(record):
        kind = decl.get("kind")
        if kind == "AccessSpecDecl":
            access = decl.get("access", "private")
        elif (
            kind in {"CXXConstructorDecl", "CXXDestructorDecl", "CXXMethodDecl"}
            and decl.get("access", access) in {"public", "protected"}
            and not decl.get("isImplicit")
            and not decl.get("explicitlyDeleted")
            and isinstance(name := decl.get("mangledName"), str)
            and name.startswith("_Z")
        ):
            names.add(name)
            names.update(sibling_spellings(name, only=EMITTED_VARIANTS))
    return names


def _sole_specialization(
    family: str | None, instances: dict[str, set[str]]
) -> str | None:
    """The one complete specialization of *family*, or ``None`` when there is
    none or more than one (never a guess between siblings)."""
    if not family:
        return None
    found = {
        name
        for names in instances.values()
        for name in names
        if specialized_template(name) == family
    }
    return found.pop() if len(found) == 1 else None


def _observed_base_members(
    probe: _Node, scope: str, samples: list[tuple[str, str]], witness: Path
) -> dict[str, tuple[str, ...]]:
    nodes = [probe]
    alias_ids = {}
    while nodes:
        node = nodes.pop()
        if node.get("kind") == "NamespaceDecl" and node.get("loc", {}).get(
            "file"
        ) == str(witness):
            for declaration in ast_inner(node):
                if declaration.get("kind") == "TypeAliasDecl":
                    alias_ids[declaration.get("name")] = record_alias_target_id(
                        declaration
                    )
        nodes.extend(child for child in ast_inner(node) if isinstance(child, dict))

    parser = _ClangAstParser(probe, set(), set())
    index = parser._base_lookup_index()
    resolver = resolver_for(index)
    instances: dict[str, set[str]] = defaultdict(set)
    for name, node in index.items():
        if node.get("kind") == "ClassTemplateSpecializationDecl" and (
            isinstance(ident := node.get("id"), str) and node.get("completeDefinition")
        ):
            instances[ident].add(name)
    observed = {}
    for i, (target, _) in enumerate(samples):
        concrete = instances.get(alias_ids.get(_witness_alias(i)) or "", set())
        derived = {name for name in concrete if specialized_template(name) == target}
        if len(derived) != 1:
            continue
        name = derived.pop()
        instance = index[name]
        aliases = _base_alias_ids(instance)
        members: set[str] = set()
        for base in instance.get("bases", ()):
            if base.get("access") != "public":
                continue
            canonical = base.get("type", {}).get("desugaredQualType")
            candidates = aliases.get(canonical, set())
            selected = resolver.resolve(base, name)
            if candidates:
                exact = {s for ident in candidates for s in instances.get(ident, ())}
                if len(exact) != 1 or selected not in (None, *exact):
                    continue
                selected = next(iter(exact))
            elif selected is None and canonical:
                # Clang prints a canonical base whose arguments all equal the
                # template's defaults as ``family<>``, which names no record.
                # A base is a complete specialization of its family, so when
                # the probe holds exactly one, it is the base.
                selected = _sole_specialization(
                    specialized_template(canonical), instances
                )
            if (
                selected is not None
                and (family := specialized_template(selected))
                and (
                    selected in index
                    and index[selected].get("completeDefinition") is True
                    and selected.startswith(f"{scope}::")
                    and _internal_scope(family)
                )
            ):
                members.update(_accessible_members(index[selected]))
        if members:
            observed[target] = tuple(sorted(members))
    return observed


def record_template_base_witnesses(
    root: _Node,
    headers: list[Path],
    header_roots: tuple[str, ...],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
    *,
    include_roots: tuple[str, ...] = (),
) -> None:
    """Sample simple public templates without adding probe declarations to a dump."""
    if WITNESSED_PATTERNS in root and WITNESSED_BASE_MEMBERS in root:
        return
    probes, defaults, locations = _probe_names(root, header_roots, include_roots)
    plans = [
        (False, scope, samples)
        for scope, samples in probes.items()
        if WITNESSED_PATTERNS not in root
    ] + [
        (True, scope, samples)
        for scope, samples in defaults.items()
        if WITNESSED_BASE_MEMBERS not in root
    ]
    if not plans:
        return
    selected: dict[str, tuple[str, ...]] = {}
    members: dict[str, tuple[str, ...]] = {}
    for use_defaults, scope, samples in plans:
        remaining = remaining_scan_budget()
        timeout = 12.0 if remaining is None else min(12.0, remaining / 2)
        if timeout < 0.5:
            cache_dep_manifest.note_uncacheable()
            break
        outputs: list[Path] = []
        try:
            with tempfile.TemporaryDirectory(prefix="abicheck-base-pattern-") as work:
                source = Path(work) / "probe.hpp"
                if use_defaults:
                    parts = scope.split("::")
                    body = (
                        "".join(f"namespace {part} {{\n" for part in parts)
                        + "".join(
                            f"using {_witness_alias(i)} = {spelling};"
                            f'static_assert(sizeof({_witness_alias(i)}) > 0, "complete type");\n'
                            for i, (_, spelling) in enumerate(samples)
                        )
                        + "}\n" * len(parts)
                    )
                else:
                    body = "".join(
                        f'static_assert(sizeof({spelling}) > 0, "complete type");\n'
                        for _, spelling in samples
                    )
                source.write_text(
                    clang_aggregate_text(headers) + body,
                    encoding="utf-8",
                )
                argv = command(source)
                argv[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", scope]
                result = run_ast(argv, timeout=timeout, on_created=outputs.append)
                if result.returncode != 0 or not outputs:
                    continue
                if outputs[-1].stat().st_size > _MAX_OUTPUT_BYTES:
                    continue
                probe = _scoped_probe_ast(
                    outputs[-1],
                    scope,
                    locations[scope],
                    source if use_defaults else None,
                )
                if not cache_dep_manifest.verify(manifest):
                    cache_dep_manifest.note_uncacheable()
                    return
                if use_defaults:
                    members.update(
                        _observed_base_members(probe, scope, samples, source)
                    )
                    continue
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
    root.setdefault(WITNESSED_PATTERNS, selected)
    root.setdefault(WITNESSED_BASE_MEMBERS, members)
