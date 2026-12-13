# SPDX-License-Identifier: Apache-2.0
"""Observe the effective LLVM vector features of C target attributes."""

from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from ...._compiler_options import clang_ast_dump_tail
from ....deadline import run_bounded
from ....model.call_interface import CLANG_VECTOR_RETURN_WIDTH_PREFIX
from ... import cache_dep_manifest
from ..ast_config import clang_aggregate_text
from .ast_inner import ast_inner

TARGET_VECTOR_WIDTHS = "_abicheck_c_target_vector_widths"
_VALID_WIDTHS = {"16", "32", "64", "unknown"}
_FUNCTION = re.compile(r"^(?:\|-|`-)FunctionDecl\b.*?\b([a-zA-Z_]\w*) '")
_TARGET = re.compile(r'^.[ ](?:\|-|`-)TargetAttr\b.*? "([A-Za-z0-9_+=., -]+)"$')
_TRIPLE = re.compile(r'^target triple = "x86_64-[^"]*\blinux\b[^"]*"$', re.M)
_ATTRS = re.compile(r'^attributes #(\d+) = \{.*?"target-features"="([^"]+)"', re.M)
_LP64 = re.compile(r'^target datalayout = "[^"]*\bp:32:', re.M)


def _target_literals(lines: Iterable[str], names: set[str]) -> dict[str, str]:
    """Join direct file-scope C attributes by their unqualified declaration name."""
    observed: dict[str, set[str]] = defaultdict(set)
    name = None
    for line in lines:
        if line.startswith(("|-", "`-")):
            decl = _FUNCTION.match(line)
            name = decl[1] if decl and decl[1] in names else None
        elif name and (target := _TARGET.match(line)):
            observed[name].add(target[1])
    return {
        name: next(iter(values))
        for name, values in observed.items()
        if len(values) == 1
    }


def _targets(root: dict[str, Any]) -> dict[str, set[str]]:
    symbols: dict[str, set[str]] = defaultdict(set)
    for node in ast_inner(root):
        if not isinstance(node, dict) or node.get("kind") != "FunctionDecl":
            continue
        name, mangled = node.get("name"), node.get("mangledName")
        if (
            isinstance(name, str)
            and isinstance(mangled, str)
            and any(
                attr.get("kind") == "TargetAttr"
                for attr in ast_inner(node)
                if isinstance(attr, dict)
            )
        ):
            symbols[name].add(mangled)
    return dict(symbols)


def _register_widths(ir: str, prefix: str) -> dict[str, str]:
    if not _TRIPLE.search(ir) or _LP64.search(ir):
        return {}
    groups = {
        group: frozenset(features.split(",")) for group, features in _ATTRS.findall(ir)
    }
    widths = {}
    pattern = re.compile(rf"^define [^\n]*@({re.escape(prefix)}\d+)\(\) #(\d+) ", re.M)
    for fn, group in pattern.findall(ir):
        features = groups.get(group, ())
        if "+sse2" in features:
            widths[fn] = (
                "64" if "+avx512f" in features else "32" if "+avx" in features else "16"
            )
    return widths


def record_c_target_vector_widths(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest | None,
) -> None:
    prior = c_target_vector_widths(root)
    if prior and "unknown" not in prior.values():
        return
    symbols = _targets(root)
    if not symbols:
        return
    widths = {mangled: "unknown" for keys in symbols.values() for mangled in keys}
    root[TARGET_VECTOR_WIDTHS] = widths
    if manifest is None:
        return
    ast_files: list[Path] = []
    try:
        with TemporaryDirectory(prefix="abicheck-c-target-") as scratch:
            source = Path(scratch) / "aggregate.h"
            source.write_text(clang_aggregate_text(headers), encoding="utf-8")
            argv = command(source)
            tail = clang_ast_dump_tail(str(source))
            if argv[-len(tail) :] != tail:
                return
            argv[-2] = "-ast-dump"
            result = run_ast(argv, timeout=120, on_created=ast_files.append)
            if result.returncode or not ast_files:
                return
            with ast_files[-1].open(encoding="utf-8", errors="replace") as lines:
                attrs = _target_literals(lines, set(symbols))
            if not attrs:
                return
            prefix = f"__abicheck_features_{uuid4().hex}_"
            helpers = {
                f"{prefix}{i}": literal
                for i, literal in enumerate(sorted(set(attrs.values())))
            }
            source.write_text(
                "".join(
                    f"__attribute__((target({json.dumps(literal)}))) void {fn}(void) {{}}\n"
                    for fn, literal in helpers.items()
                ),
                encoding="utf-8",
            )
            ir = run_bounded(
                [*argv[: -len(tail)], "-S", "-emit-llvm", str(source), "-o", "-"],
                capture_output=True,
                text=True,
                timeout=120,
            )
            if ir.returncode or not cache_dep_manifest.verify(manifest):
                return
            resolved = {
                helpers[fn]: width
                for fn, width in _register_widths(ir.stdout, prefix).items()
            }
            for name, literal in attrs.items():
                if literal in resolved:
                    for mangled in symbols[name]:
                        widths[mangled] = resolved[literal]
    except (OSError, ValueError, subprocess.SubprocessError):
        cache_dep_manifest.note_uncacheable()
    finally:
        for ast in ast_files:
            ast.unlink(missing_ok=True)


def c_target_vector_widths(root: dict[str, Any]) -> dict[str, str]:
    widths = root.get(TARGET_VECTOR_WIDTHS, {})
    return (
        {
            name: width
            for name, width in widths.items()
            if isinstance(name, str)
            and isinstance(width, str)
            and width in _VALID_WIDTHS
        }
        if isinstance(widths, dict)
        else {}
    )


def c_target_vector_metadata(widths: dict[str, str]) -> dict[str, str]:
    return {
        CLANG_VECTOR_RETURN_WIDTH_PREFIX + name: width for name, width in widths.items()
    }
