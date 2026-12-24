# SPDX-License-Identifier: Apache-2.0
"""Compiler-evaluated noexcept conditions tied to function declarations."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text, clang_module_input
from .ast_inner import ast_inner
from .callable_alias_types import callable_pointer_prototype
from .functions import _function_qualifiers
from .qualifiers import EVALUATED_NOEXCEPT, is_noexcept_qualifier

_IDENT = re.compile(r"[A-Za-z_]\w*", re.ASCII)
_NONSPACE = re.compile(r"\S")
_FUNCTIONS = {
    "FunctionDecl",
    "CXXMethodDecl",
    "CXXConstructorDecl",
    "CXXDestructorDecl",
}
_ALIAS_KINDS = {"TypeAliasDecl", "TypedefDecl"}
_SCOPES = {"NamespaceDecl", "CXXRecordDecl"}
_CONTAINERS = {
    "TranslationUnitDecl",
    "LinkageSpecDecl",
    "ExportDecl",
    "ClassTemplateDecl",
    "ClassTemplateSpecializationDecl",
    "FunctionTemplateDecl",
}
log = logging.getLogger(__name__)
Node = dict[str, Any]


def _type(node: Node) -> str:
    return str((node.get("type") or {}).get("qualType", ""))


def _members(
    node: Node, scope: tuple[str, ...] | None
) -> Iterator[tuple[tuple[str, ...] | None, Node]]:
    accessible = node.get("tagUsed") != "class"
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        if child.get("kind") == "AccessSpecDecl":
            accessible = child.get("access") == "public"
        else:
            yield scope if accessible else None, child


def _declarations(root: Node) -> Iterator[tuple[tuple[str, ...] | None, Node]]:
    pending: list[tuple[tuple[str, ...] | None, Node]] = [((), root)]
    while pending:
        scope, node = pending.pop()
        kind = node.get("kind")
        if node.get("isImplicit"):
            continue
        if kind in _FUNCTIONS or kind in _ALIAS_KINDS:
            yield scope, node
            continue
        if kind in _SCOPES:
            name = node.get("name")
            scope = (
                (*scope, name)
                if scope is not None
                and isinstance(name, str)
                and _IDENT.fullmatch(name)
                else None
            )
        elif kind not in _CONTAINERS:
            continue
        elif kind in {
            "ClassTemplateDecl",
            "ClassTemplateSpecializationDecl",
            "FunctionTemplateDecl",
        }:
            # A template or an overload needs an exact compiler-resolved witness.
            if kind == "FunctionTemplateDecl":
                yield scope, node  # It also makes a same-name concrete probe ambiguous.
            scope = None
        pending.extend(reversed(list(_members(node, scope))))


def _alias_value(alias: Node) -> tuple[str, str, bool] | None:
    children = ast_inner(alias)
    if len(children) != 1 or children[0].get("kind") != "DecltypeType":
        return None
    parts = ast_inner(children[0])
    if len(parts) != 2:
        return None
    expr, proto = parts
    if expr.get("kind") == "UnaryOperator" and expr.get("opcode") == "&":
        operands = ast_inner(expr)
        pointer = callable_pointer_prototype({"inner": [proto]})
        if len(operands) != 1 or pointer is None:
            return None
        expr, proto = operands[0], pointer[1]
    if expr.get("kind") != "DeclRefExpr" or proto.get("kind") != "FunctionProtoType":
        return None
    ref = expr.get("referencedDecl") or {}
    value = proto.get("conditionEvaluatesTo")
    if (
        ref.get("kind") not in _FUNCTIONS
        or not isinstance(identity := ref.get("id"), str)
        or proto.get("exceptionSpec") != "noexcept"
        or not isinstance(value, bool)
        or (spelling := _type(proto)) != _type(ref)
    ):
        return None
    return identity, spelling, value


def _file(node: Node) -> str:
    loc = node.get("loc") or {}
    return str((loc.get("expansionLoc") or loc).get("file", ""))


def _candidate_probes(
    by_path: dict[tuple[str, ...], list[Node]], headers: list[Path]
) -> Iterator[tuple[tuple[str, ...], list[Node]]]:
    files = {str(path.resolve()) for path in headers}
    for path, nodes in by_path.items():
        if not any(_file(node) in files for node in nodes):
            continue
        symbols = {node.get("mangledName") for node in nodes}
        if len(symbols) != 1 or None in symbols:
            continue
        pending = [
            node
            for node in nodes
            if node.get("kind") in {"FunctionDecl", "CXXMethodDecl"}
            and EVALUATED_NOEXCEPT not in node
            and not (node.get("immediate") or node.get("explicitlyDeleted"))
            and is_noexcept_qualifier(_function_qualifiers(_type(node))) is None
        ]
        if pending:
            yield path, pending


def _read_probes(text: str, probes: dict[str, list[Node]]) -> None:
    decoder = json.JSONDecoder()
    i = 0
    while (match := _NONSPACE.search(text, i)) is not None:
        alias, i = decoder.raw_decode(text, match.start())
        if not isinstance(alias, dict) or (observed := _alias_value(alias)) is None:
            continue
        _, spelling, value = observed
        for node in probes.get(alias.get("name", ""), ()):
            if _type(node) == spelling:
                node[EVALUATED_NOEXCEPT] = value


def _record_deduced_destructors(declared: list[Node]) -> None:
    """A destructor without a specification is non-throwing unless a subobject's
    destructor may throw ([except.spec]/8). Clang leaves that specification
    unevaluated, so it is read only where no declared destructor may throw."""
    destructors = [n for n in declared if n.get("kind") == "CXXDestructorDecl"]
    unspelled = []
    for node in destructors:
        qualifiers = _function_qualifiers(_type(node))
        if "noexcept" not in qualifiers and "throw" not in qualifiers:
            unspelled.append(node)
        elif is_noexcept_qualifier(qualifiers) is not True:
            return
    for node in unspelled:
        node[EVALUATED_NOEXCEPT] = True


def record_noexcept_values(
    root: object,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest | None,
) -> None:
    """Use exact decltype witnesses and probe directly addressable declarations."""
    if not isinstance(root, dict) or root.get("kind") != "TranslationUnitDecl":
        return
    by_path: dict[tuple[str, ...], list[Node]] = defaultdict(list)
    by_id: dict[tuple[str, str], list[Node]] = defaultdict(list)
    witnesses: dict[tuple[str, str], set[bool]] = defaultdict(set)
    declared = list(_declarations(root))
    _record_deduced_destructors([node for _, node in declared])
    for scope, node in declared:
        if node.get("kind") in _ALIAS_KINDS:
            if (observed := _alias_value(node)) is not None:
                identity, spelling, value = observed
                witnesses[identity, spelling].add(value)
            continue
        if isinstance(node_id := node.get("id"), str):
            by_id[node_id, _type(node)].append(node)
        if (
            scope is not None
            and isinstance(name := node.get("name"), str)
            and _IDENT.fullmatch(name)
        ):
            by_path[(*scope, name)].append(node)
    for identity_and_type, values in witnesses.items():
        if len(values) == 1:
            (value,) = values
            for node in by_id.get(identity_and_type, ()):
                node[EVALUATED_NOEXCEPT] = value
    if manifest is None or clang_module_input(headers) is not None:
        return
    candidates = list(_candidate_probes(by_path, headers))
    if not candidates:
        return
    prefix = f"__abicheck_noexcept_{uuid4().hex}_"
    declarations = []
    probes = {}
    for i, (path, nodes) in enumerate(candidates):
        name = f"{prefix}{i}"
        guard = " && ".join(f"!defined({part})" for part in path)
        qualified = "::" + "::".join(path)
        declarations.append(
            f"#if {guard}\nusing {name} = decltype(&{qualified});\n#endif\n"
        )
        probes[name] = nodes
    outputs: list[Path] = []
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-noexcept-") as work:
            source = Path(work) / "probe.cpp"
            source.write_text(
                clang_aggregate_text(headers) + "".join(declarations), encoding="utf-8"
            )
            cmd = command(source)
            cmd[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", prefix]
            result = run_ast(cmd, timeout=120, on_created=outputs.append)
            if (
                result.returncode == 0
                and outputs
                and cache_dep_manifest.verify(manifest)
            ):
                _read_probes(outputs[-1].read_text(encoding="utf-8"), probes)
            else:
                cache_dep_manifest.note_uncacheable()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("No unambiguous compiled noexcept probe result: %s", exc)
    finally:
        for output in outputs:
            output.unlink(missing_ok=True)
