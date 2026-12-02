# SPDX-License-Identifier: Apache-2.0
"""Obtain evaluated integer values of direct cooked floating user-defined literals."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner

VALUES_KEY = "_abicheck_literal_integer_values"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_INTEGER = re.compile(r"-?[0-9]+")
_NONSPACE = re.compile(r"\S")
log = logging.getLogger(__name__)
Node = dict[str, Any]


def _declarations(
    node: Node,
    scope: tuple[str, ...] = (),
) -> Iterator[tuple[tuple[str, ...], Node]]:
    kind, name = node.get("kind"), node.get("name")
    if kind == "NamespaceDecl" and isinstance(name, str) and _IDENT.fullmatch(name):
        scope = (*scope, name)
    elif kind not in {"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"}:
        if kind == "VarDecl" and isinstance(name, str) and _IDENT.fullmatch(name):
            yield (*scope, name), node
        return
    for child in ast_inner(node):
        if isinstance(child, dict):
            yield from _declarations(child, scope)


def _type(node: Node) -> str:
    return str(node.get("type", {}).get("qualType", ""))


def _is_cooked_floating(node: Node) -> bool:
    if node.get("constexpr") is not True or _type(node) != "const int":
        return False
    parts = ast_inner(node)
    expr = parts[0] if len(parts) == 1 else None
    if isinstance(expr, dict) and expr.get("kind") == "ConstantExpr":
        parts = ast_inner(expr)
        expr = parts[0] if len(parts) == 1 else None
    if not isinstance(expr, dict) or expr.get("kind") != "UserDefinedLiteral":
        return False
    parts = ast_inner(expr)
    if len(parts) != 2 or not all(isinstance(part, dict) for part in parts):
        return False
    callee, argument = parts
    return (
        _type(callee) == "int (*)(long double)"
        and argument.get("kind") == "FloatingLiteral"
        and _type(argument) == "long double"
    )


def _probe_declaration(prefix: str, index: int, path: tuple[str, ...]) -> str:
    guard = " && ".join(f"!defined({part})" for part in path)
    return (
        f"#if {guard}\n"
        f"enum : int {{ {prefix}{index} = ::{'::'.join(path)} }};\n"
        "#endif\n"
    )


def _read_values(text: str, probes: dict[str, str]) -> dict[str, int]:
    observed: dict[str, int] = {}
    decoder = json.JSONDecoder()
    offset = 0
    while match := _NONSPACE.search(text, offset):
        node, offset = decoder.raw_decode(text, match.start())
        if not isinstance(node, dict) or node.get("kind") != "EnumConstantDecl":
            continue
        name = node.get("name")
        children = ast_inner(node)
        if (
            name not in probes
            or len(children) != 1
            or not isinstance(children[0], dict)
        ):
            continue
        result = children[0]
        value = result.get("value")
        if (
            result.get("kind") == "ConstantExpr"
            and isinstance(value, str)
            and _INTEGER.fullmatch(value)
        ):
            observed[probes[name]] = int(value)
    return observed


def record_literal_values(
    root: object,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest,
) -> None:
    """Collect values in one unchanged-target JSON pass over the same headers.

    The compiler evaluates the public declaration as an enumerator initializer
    and returns its integer as a JSON ConstantExpr. Named namespace declarations
    are used only when their spelling identifies exactly one original VarDecl.
    """
    if not isinstance(root, dict):
        return  # The graph-only acquisition can return a derived-cache sentinel.
    declarations = list(_declarations(root))
    seen = Counter(path for path, _ in declarations)
    paths = [
        path
        for path, node in declarations
        if seen[path] == 1 and _is_cooked_floating(node)
    ]
    if not paths:
        return
    prefix = f"__abicheck_literal_{uuid4().hex}_"
    names = {f"{prefix}{index}": "::".join(path) for index, path in enumerate(paths)}
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-literal-") as work:
            source = Path(work) / "probe.hpp"
            source.write_text(
                clang_aggregate_text(headers)
                + "".join(
                    _probe_declaration(prefix, index, path)
                    for index, path in enumerate(paths)
                ),
                encoding="utf-8",
            )
            cmd = command(source)
            cmd[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", prefix]
            outputs: list[Path] = []
            try:
                result = run_ast(cmd, timeout=120, on_created=outputs.append)
                if result.returncode != 0 or not outputs:
                    raise ValueError("Clang did not produce the literal constant AST")
                if not cache_dep_manifest.verify(manifest):
                    raise ValueError(
                        "header inputs changed during the literal constant probe"
                    )
                root[VALUES_KEY] = _read_values(
                    outputs[-1].read_text(encoding="utf-8"), names
                )
            finally:
                for output in outputs:
                    output.unlink(missing_ok=True)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("Literal constant probe unavailable: %s", exc)
