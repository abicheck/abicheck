# SPDX-License-Identifier: Apache-2.0
"""Ask Clang for the return type hidden by a C typeof expression."""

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
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner
from .context import qualtype, qualtype_desugared
from .return_type import C_TYPEOF_RETURN_BASE_KEY, C_TYPEOF_RETURN_KEY, return_type

log = logging.getLogger(__name__)
C_TYPEOF_RETURN_GAP = "C typeof return type: the compiler-resolved type was unavailable"
C_TYPEOF_GAP_KEY = "_abicheck_c_typeof_return_gap"
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_TYPEOF = re.compile(r"(?:typeof(?:_unqual)?|__typeof(?:__)?|__typeof_unqual__)\s*\(")
_NONSPACE = re.compile(r"\S")
_Node = dict[str, Any]


def _read_nodes(text: str) -> Iterator[_Node]:
    decoder = json.JSONDecoder()
    cursor = 0
    while start := _NONSPACE.search(text, cursor):
        node, cursor = decoder.raw_decode(text, start.start())
        if isinstance(node, dict):
            yield node


def _children(node: _Node) -> list[_Node]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


def _resolved_typeof(node: _Node) -> tuple[str, str] | None:
    """Return the declared type and the separately resolved typeof leaf."""
    suffixes: list[str] = []
    while node.get("kind") in {"PointerType", "QualType"}:
        children = _children(node)
        if len(children) != 1:
            return None
        child = children[0]
        # Clang spells these wrappers after their child. Stop on unfamiliar
        # forms, such as a function-pointer declarator with infix parentheses.
        outer, inner = qualtype(node), qualtype(child)
        if not inner or not outer.startswith(inner):
            return None
        suffixes.append(outer[len(inner) :])
        node = child
    if node.get("kind") not in {"TypeOfExprType", "TypeOfType"}:
        return None
    underlying = _children(node)
    if not underlying or not str(underlying[-1].get("kind", "")).endswith("Type"):
        return None
    base = qualtype_desugared(underlying[-1])
    # Array and function declarators need a spiral rewrite to add a pointer.
    if not base or (suffixes and any(token in base for token in "()[]")):
        return None
    return base + "".join(reversed(suffixes)), base


def _return_typeof(alias: _Node) -> tuple[str, str, str] | None:
    # The alias exposes a TypeOfExprType whose last child is the function
    # type. The first child of that type is its return type, even for an
    # unprototyped declaration. The last child of the return's TypeOfExprType
    # is Clang's resolved type, after any typeof_unqual qualifier removal.
    children = _children(alias)
    if len(children) != 1 or children[0].get("kind") != "TypeOfExprType":
        return None
    operand = _children(children[0])
    if not operand or operand[-1].get("kind") not in {
        "FunctionProtoType",
        "FunctionNoProtoType",
    }:
        return None
    function = _children(operand[-1])
    resolved = _resolved_typeof(function[0]) if function else None
    return (qualtype(operand[-1]), *resolved) if resolved is not None else None


def _typeof_functions(root: _Node) -> dict[str, list[_Node]]:
    functions: dict[str, list[_Node]] = defaultdict(list)
    for node in _children(root):
        name = node.get("name")
        spelling = qualtype(node) if node.get("kind") == "FunctionDecl" else ""
        if (
            "typeof" in spelling
            and not node.get("isImplicit")
            and isinstance(name, str)
            and _IDENTIFIER.fullmatch(name)
            and _TYPEOF.match(return_type(spelling))
        ):
            functions[name].append(node)
    return functions


def _bind_return_types(
    text: str, aliases: dict[str, str], functions: dict[str, list[_Node]]
) -> None:
    for alias in _read_nodes(text):
        name = aliases.get(alias.get("name", ""))
        if name is not None and (result_type := _return_typeof(alias)):
            function_type, spelling, base = result_type
            for node in functions[name]:
                if qualtype(node) == function_type:
                    node[C_TYPEOF_RETURN_KEY] = spelling
                    node[C_TYPEOF_RETURN_BASE_KEY] = base


def record_c_typeof_returns(
    root: _Node,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest | None,
) -> None:
    """Resolve file-scope C functions in one syntax-only pass with the same flags."""
    functions = _typeof_functions(root)
    if not functions:
        return

    root[C_TYPEOF_GAP_KEY] = True
    if manifest is None:
        return
    prefix = f"__abicheck_typeof_{uuid4().hex}_"
    aliases = {f"{prefix}{index}": name for index, name in enumerate(functions)}
    declarations = "".join(
        f"#if !defined({name})\ntypedef __typeof__({name}) {alias};\n#endif\n"
        for alias, name in aliases.items()
    )
    outputs: list[Path] = []
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-typeof-") as work:
            source = Path(work) / "probe.h"
            source.write_text(
                clang_aggregate_text(headers) + declarations, encoding="utf-8"
            )
            cmd = command(source)
            cmd[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", prefix]
            result = run_ast(cmd, timeout=120, on_created=outputs.append)
            if (
                result.returncode
                or not outputs
                or not cache_dep_manifest.verify(manifest)
            ):
                raise ValueError("Clang did not establish the C typeof return types")
            _bind_return_types(
                outputs[-1].read_text(encoding="utf-8"), aliases, functions
            )
            if all(
                C_TYPEOF_RETURN_KEY in node
                for nodes in functions.values()
                for node in nodes
            ):
                root.pop(C_TYPEOF_GAP_KEY, None)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("C typeof return probe unavailable: %s", exc)
    finally:
        for output in outputs:
            output.unlink(missing_ok=True)
