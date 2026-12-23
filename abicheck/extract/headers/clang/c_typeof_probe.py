# SPDX-License-Identifier: Apache-2.0
"""Ask Clang for C declarator types hidden by typeof expressions."""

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
from .context import (
    C_TYPEOF_DECLARATOR_BASE_KEY,
    C_TYPEOF_DECLARATOR_KEY,
    qualtype,
    qualtype_desugared,
)
from .return_type import C_TYPEOF_RETURN_BASE_KEY, C_TYPEOF_RETURN_KEY, return_type

log = logging.getLogger(__name__)
C_TYPEOF_TYPE_GAP = "C typeof declarator: the compiler-resolved type was unavailable"
C_TYPEOF_GAP_KEY = "_abicheck_c_typeof_declarator_gap"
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


def _alias_type(alias: _Node) -> _Node | None:
    # The last child of the alias's TypeOfExprType is Clang's actual type
    # for the referenced declaration, after its unevaluated expression.
    children = _children(alias)
    if len(children) != 1 or children[0].get("kind") != "TypeOfExprType":
        return None
    operand = _children(children[0])
    return operand[-1] if operand else None


def _parameters(node: _Node) -> list[_Node]:
    return [child for child in _children(node) if child.get("kind") == "ParmVarDecl"]


def _type_targets(node: _Node) -> Iterator[tuple[_Node, str, str]]:
    spelling = qualtype(node)
    if "typeof" not in spelling:
        return
    if node.get("kind") in {"VarDecl", "FieldDecl"}:
        if _TYPEOF.match(spelling):
            yield node, C_TYPEOF_DECLARATOR_KEY, C_TYPEOF_DECLARATOR_BASE_KEY
    elif node.get("kind") == "FunctionDecl":
        if _TYPEOF.match(return_type(spelling)):
            yield node, C_TYPEOF_RETURN_KEY, C_TYPEOF_RETURN_BASE_KEY
        for param in _parameters(node):
            if _TYPEOF.match(qualtype(param)):
                yield param, C_TYPEOF_DECLARATOR_KEY, C_TYPEOF_DECLARATOR_BASE_KEY


def _typeof_declarations(root: _Node) -> dict[str, list[_Node]]:
    declarations: dict[str, list[_Node]] = defaultdict(list)
    for node in _children(root):
        name = node.get("name")
        tag = node.get("tagUsed")
        if (
            node.get("kind") == "RecordDecl"
            and isinstance(tag, str)
            and tag in {"struct", "union"}
            and isinstance(name, str)
            and _IDENTIFIER.fullmatch(name)
        ):
            for field in _children(node):
                member = field.get("name")
                if (
                    field.get("kind") == "FieldDecl"
                    and not field.get("isBitfield")
                    and isinstance(member, str)
                    and _IDENTIFIER.fullmatch(member)
                    and any(_type_targets(field))
                ):
                    declarations[f"(({tag} {name} *)0)->{member}"].append(field)
        if (
            node.get("kind") in {"FunctionDecl", "VarDecl"}
            and not node.get("isImplicit")
            and isinstance(name, str)
            and _IDENTIFIER.fullmatch(name)
            and any(_type_targets(node))
        ):
            declarations[name].append(node)
    return declarations


def _bind_type(node: _Node, type_node: _Node, key: str, base_key: str) -> None:
    if resolved := _resolved_typeof(type_node):
        node[key], node[base_key] = resolved


def _bind_function_types(node: _Node, function: _Node) -> None:
    if function.get("kind") not in {"FunctionProtoType", "FunctionNoProtoType"}:
        return
    types = _children(function)
    if not types:
        return
    _bind_type(node, types[0], C_TYPEOF_RETURN_KEY, C_TYPEOF_RETURN_BASE_KEY)
    params = _parameters(node)
    if len(types) != len(params) + 1:
        return
    for param, param_type in zip(params, types[1:], strict=True):
        # Function type printing can drop an outer qualifier or adjust an
        # array parameter. Match the recorded declaration before using it.
        if qualtype(param) == qualtype(param_type):
            _bind_type(
                param, param_type, C_TYPEOF_DECLARATOR_KEY, C_TYPEOF_DECLARATOR_BASE_KEY
            )


def _bind_declarator_types(
    text: str, aliases: dict[str, str], declarations: dict[str, list[_Node]]
) -> None:
    for alias in _read_nodes(text):
        name = aliases.get(alias.get("name", ""))
        target = _alias_type(alias)
        if name is None or target is None:
            continue
        for node in declarations[name]:
            if qualtype(node) != qualtype(target):
                continue
            if node.get("kind") == "FunctionDecl":
                _bind_function_types(node, target)
            else:
                _bind_type(
                    node, target, C_TYPEOF_DECLARATOR_KEY, C_TYPEOF_DECLARATOR_BASE_KEY
                )


def record_c_typeof_declarators(
    root: _Node,
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest | None,
) -> None:
    """Resolve named C fields, file-scope variables and signatures with the original flags."""
    declarations_by_name = _typeof_declarations(root)
    if not declarations_by_name:
        return

    root[C_TYPEOF_GAP_KEY] = True
    if manifest is None:
        return
    prefix = f"__abicheck_typeof_{uuid4().hex}_"
    aliases = {
        f"{prefix}{index}": name for index, name in enumerate(declarations_by_name)
    }
    declarations: list[str] = []
    for alias, name in aliases.items():
        # The only expressions we emit are a bare identifier or access
        # to a named member of a file-scope struct/union. Guard both
        # identifiers against macros defined later in the header.
        guard = " && ".join(
            f"!defined({token})" for token in re.findall(r"[A-Za-z_]\w*", name)
        )
        declarations.append(
            f"#if {guard}\ntypedef __typeof__({name}) {alias};\n#endif\n"
        )
    outputs: list[Path] = []
    try:
        with tempfile.TemporaryDirectory(prefix="abicheck-typeof-") as work:
            source = Path(work) / "probe.h"
            source.write_text(
                clang_aggregate_text(headers) + "".join(declarations), encoding="utf-8"
            )
            cmd = command(source)
            cmd[-1:-1] = ["-Xclang", "-ast-dump-filter", "-Xclang", prefix]
            result = run_ast(cmd, timeout=120, on_created=outputs.append)
            if (
                result.returncode
                or not outputs
                or not cache_dep_manifest.verify(manifest)
            ):
                raise ValueError(
                    "Clang did not establish the C typeof declarator types"
                )
            targets = [
                (child, key)
                for nodes in declarations_by_name.values()
                for node in nodes
                for child, key, _ in _type_targets(node)
            ]
            _bind_declarator_types(
                outputs[-1].read_text(encoding="utf-8"), aliases, declarations_by_name
            )
            if all(key in node for node, key in targets):
                root.pop(C_TYPEOF_GAP_KEY, None)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        cache_dep_manifest.note_uncacheable()
        log.debug("C typeof declarator probe unavailable: %s", exc)
    finally:
        for output in outputs:
            output.unlink(missing_ok=True)
