# SPDX-License-Identifier: Apache-2.0
"""Observe which direct, named C union arguments Clang lowers to memory."""

from __future__ import annotations

import re
import subprocess
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from ...._compiler_options import clang_ast_dump_tail
from ....deadline import run_bounded
from ....model.call_interface import CLANG_SYSV_UNION_ARGUMENT_PREFIX
from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner

UNION_ARGUMENTS = "_abicheck_c_union_arguments"
_IDENT = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_TAG = re.compile(r"(?:(?:const|volatile)\s+)*union ([a-zA-Z_][a-zA-Z_0-9]*)")
_NATIVE_TRIPLE = re.compile(r'^target triple = "x86_64-[^"\n]*\blinux\b[^"\n]*"$', re.M)
_ILP32_LAYOUT = re.compile(r'^target datalayout = "[^"\n]*\bp:32:', re.M)
_DECLARATION = re.compile(
    r"^declare [^\n@]+@([a-zA-Z_]\w*)\(([^\n]*)\)(?= #\d+|$)", re.M
)
_MEMORY = re.compile(r"\bbyval\(%union\.([a-zA-Z_]\w*)(?:\.\d+)?\)")


def _functions(root: dict[str, Any]) -> dict[str, Counter[str]]:
    functions: dict[str, Counter[str]] = {}
    for node in ast_inner(root):
        if (
            not isinstance(node, dict)
            or node.get("kind") != "FunctionDecl"
            or node.get("storageClass") == "static"
        ):
            continue
        name = node.get("name")
        if (
            not isinstance(name, str)
            or not _IDENT.fullmatch(name)
            or name != node.get("mangledName")
        ):
            continue
        tags: Counter[str] = Counter()
        for argument in ast_inner(node):
            if isinstance(argument, dict) and argument.get("kind") == "ParmVarDecl":
                typ = argument.get("type") or {}
                spelling = typ.get("desugaredQualType") or typ.get("qualType", "")
                if match := _TAG.fullmatch(spelling):
                    tags[match[1]] += 1
        if tags:
            functions[name] = tags
    return functions


def _transport(ir: str, functions: dict[str, Counter[str]]) -> dict[str, str]:
    if not _NATIVE_TRIPLE.search(ir) or _ILP32_LAYOUT.search(ir):
        return {}
    facts: dict[str, str] = {}
    for name, parameters in _DECLARATION.findall(ir):
        if name not in functions:
            continue
        tags = functions[name]
        byval = Counter(_MEMORY.findall(parameters))
        # A different LLVM tag spelling cannot establish a count of zero.
        if parameters.count("byval(") != sum(byval.values()) or any(
            tag not in tags or n > tags[tag] for tag, n in byval.items()
        ):
            continue
        facts[CLANG_SYSV_UNION_ARGUMENT_PREFIX + name] = ", ".join(
            f"{tag}: {byval[tag]}/{total} in memory"
            for tag, total in sorted(tags.items())
        )
    return facts


def record_c_union_arguments(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: cache_dep_manifest.DepManifest | None,
) -> None:
    """Compile address references to the real declarations and read their ABI."""
    if UNION_ARGUMENTS in root or manifest is None:
        return
    functions = _functions(root)
    if not functions:
        return
    prefix = f"__abicheck_union_{uuid4().hex}_"
    anchors = [
        f"#if !defined({name})\n"
        f"__attribute__((used)) __typeof__(&{name}) {prefix}{index} = &{name};\n"
        "#endif\n"
        for index, name in enumerate(functions)
    ]
    try:
        with TemporaryDirectory(prefix="abicheck-c-union-") as scratch:
            source = Path(scratch) / "unions.c"
            source.write_text(clang_aggregate_text(headers) + "".join(anchors))
            cmd = command(source)
            tail = clang_ast_dump_tail(str(source))
            if cmd[-len(tail) :] != tail:
                return
            result = run_bounded(
                [*cmd[: -len(tail)], "-S", "-emit-llvm", str(source), "-o", "-"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode or not cache_dep_manifest.verify(manifest):
                cache_dep_manifest.note_uncacheable()
                return
            root[UNION_ARGUMENTS] = _transport(result.stdout, functions)
    except (OSError, subprocess.SubprocessError):
        cache_dep_manifest.note_uncacheable()


def c_union_argument_metadata(root: dict[str, Any]) -> dict[str, str]:
    recorded = root.get(UNION_ARGUMENTS)
    if not isinstance(recorded, dict):
        return {}
    return {
        key: value
        for key, value in recorded.items()
        if isinstance(key, str)
        and key.startswith(CLANG_SYSV_UNION_ARGUMENT_PREFIX)
        and isinstance(value, str)
    }
