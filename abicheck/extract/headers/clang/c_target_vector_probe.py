# SPDX-License-Identifier: Apache-2.0
"""Observe the effective LLVM vector features of C and C-linked C++ target attributes."""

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
_C_LINKAGE = re.compile(r"^(?:\|-|`-)LinkageSpecDecl\b.* C\s*$")
_TARGET_KINDS = {
    "TargetAttr",
    "TargetClonesAttr",
    "TargetVersionAttr",
    "CPUSpecificAttr",
    "CPUDispatchAttr",
}
_TARGET = re.compile(r'^.[ ](?:\|-|`-)TargetAttr\b.*? "([A-Za-z0-9_+=., -]+)"$')
_TRIPLE = re.compile(r'^target triple = "x86_64-[^"]*\blinux\b[^"]*"$', re.M)
_ATTRS = re.compile(r'^attributes #(\d+) = \{.*?"target-features"="([^"]+)"', re.M)
_LP64 = re.compile(r'^target datalayout = "[^"]*\bp:32:', re.M)


#: The words and signs of a function type without a vector in it. A name that
#: is not here may hide one: a typedef, a record, ``bool`` in C.
_SCALAR_TYPE = re.compile(
    r"(?:\b(?:void|char|short|int|long|signed|unsigned|float|double"
    r"|const|volatile|noexcept)\b|[\s(),*])+"
)


def _passes_no_vector(node: dict[str, Any]) -> bool:
    """Whether the type of function *node* shows that no vector crosses a call.

    Its target features then decide nothing. The compiler's own headers declare
    such functions in every C++ translation unit that includes ``<immintrin.h>``
    (``_addcarryx_u32``), and asking clang about them costs one more parse of
    all headers.
    """
    declared = node.get("type")
    spelling = declared.get("qualType") if isinstance(declared, dict) else None
    return isinstance(spelling, str) and bool(_SCALAR_TYPE.fullmatch(spelling))


def _target_literals(
    lines: Iterable[str], names: set[str], *, cxx: bool = False
) -> dict[str, str]:
    """Read direct file-scope C or direct top-level extern "C" declarations."""
    observed: dict[str, set[str]] = defaultdict(set)
    name = None
    c_linkage = False
    for line in lines:
        if cxx:
            if line.startswith(("|-", "`-")):
                c_linkage = bool(_C_LINKAGE.match(line))
                name = None
                continue
            if not c_linkage:
                continue
            line = line[2:]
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


def _targets(
    root: dict[str, Any], *, cxx: bool = False, scalar_only: set[str] | None = None
) -> dict[str, set[str]]:
    """Mangled names by name. *scalar_only* receives those no vector crosses."""
    symbols: dict[str, set[str]] = defaultdict(set)
    nodes = ast_inner(root)
    if cxx:
        nodes = [
            child
            for spec in nodes
            if isinstance(spec, dict)
            and spec.get("kind") == "LinkageSpecDecl"
            and spec.get("language") == "C"
            for child in ast_inner(spec)
        ]
    blocked = set()
    for node in nodes:
        if not isinstance(node, dict) or node.get("kind") != "FunctionDecl":
            continue
        name, mangled = node.get("name"), node.get("mangledName")
        if not isinstance(name, str) or not isinstance(mangled, str):
            continue
        kinds = {attr.get("kind") for attr in ast_inner(node) if isinstance(attr, dict)}
        if "TargetAttr" in kinds:
            symbols[name].add(mangled)
            if scalar_only is not None and _passes_no_vector(node):
                scalar_only.add(mangled)
        if cxx and kinds & (_TARGET_KINDS - {"TargetAttr"}):
            blocked.add(mangled)
    if cxx:
        return {
            name: keys
            for name, keys in symbols.items()
            if len(keys) == 1 and not keys & blocked
        }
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


def _probe_literal_widths(
    source: Path,
    compiler_args: list[str],
    attrs: dict[str, str],
    manifest: cache_dep_manifest.DepManifest,
    *,
    cxx: bool,
) -> dict[str, str]:
    prefix = f"__abicheck_features_{uuid4().hex}_"
    helpers = {
        f"{prefix}{i}": literal for i, literal in enumerate(sorted(set(attrs.values())))
    }
    linkage = 'extern "C" ' if cxx else ""
    source.write_text(
        "".join(
            f"{linkage}__attribute__((target({json.dumps(literal)}))) void {fn}(void) {{}}\n"
            for fn, literal in helpers.items()
        ),
        encoding="utf-8",
    )
    ir = run_bounded(
        [*compiler_args, "-S", "-emit-llvm", str(source), "-o", "-"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if ir.returncode or not cache_dep_manifest.verify(manifest):
        return {}
    return {
        helpers[fn]: width for fn, width in _register_widths(ir.stdout, prefix).items()
    }


def record_c_target_vector_widths(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: cache_dep_manifest.DepManifest | None,
    *,
    cxx: bool = False,
) -> None:
    prior = c_target_vector_widths(root)
    if prior and "unknown" not in prior.values():
        return
    scalar_only: set[str] = set()
    symbols = _targets(root, cxx=cxx, scalar_only=scalar_only)
    if not symbols:
        return
    widths = {mangled: "unknown" for keys in symbols.values() for mangled in keys}
    root[TARGET_VECTOR_WIDTHS] = widths
    if manifest is None or widths.keys() <= scalar_only:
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
                attrs = _target_literals(lines, set(symbols), cxx=cxx)
            if cxx:
                attrs = {
                    name: attr
                    for name, attr in attrs.items()
                    if attr in {"avx", "no-avx", "avx512f", "avx,no-avx512f"}
                }
            if not attrs:
                return
            resolved = _probe_literal_widths(
                source, argv[: -len(tail)], attrs, manifest, cxx=cxx
            )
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


def cxx_target_vector_metadata(root: dict[str, Any]) -> dict[str, str]:
    """Mark C++ functions whose local ISA needs its own lowering probe."""
    pending = list(ast_inner(root))
    widths = {}
    while pending:
        node = pending.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        if kind in {
            "NamespaceDecl",
            "LinkageSpecDecl",
            "ExportDecl",
            "ExternCContextDecl",
        }:
            pending.extend(ast_inner(node))
        if kind != "FunctionDecl":
            continue
        mangled = node.get("mangledName")
        if not isinstance(mangled, str):
            continue
        if any(
            child.get("kind") in _TARGET_KINDS
            for child in ast_inner(node)
            if isinstance(child, dict)
        ):
            widths[mangled] = "unknown"
    return c_target_vector_metadata(widths)
