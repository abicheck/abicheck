# SPDX-License-Identifier: Apache-2.0
"""Observe register returns and callee cleanup in Clang's i386 C declarations."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....model.call_interface import CLANG_I386_CALL_PREFIX
from ...cache_dep_manifest import DepManifest
from .address_probe import address_ir
from .ast_inner import ast_inner

_TABLE = "_abicheck_i386_calls"
_IDENT = re.compile(r"[a-zA-Z_]\w*", re.ASCII)
_TRIPLE = re.compile(r'^target triple = "i[3-6]86-[^"\n]*\blinux\b[^"\n]*"$', re.M)
_DECL = re.compile(
    r"^declare (x86_stdcallcc )?(?:noundef )?(i32|i64|void) @([a-zA-Z_]\w*)\((.*)\)(?: #\d+)?$",
    re.M,
)
_INT = r"i32(?: noundef)?"
_ARGS = re.compile(_INT + r"(?:, " + _INT + r")*")
_SRET = re.compile(
    r"ptr (?:dead_on_unwind )?(?:writable )?sret\(%struct\.\w+\) align [1248], ("
    + _ARGS.pattern
    + r")"
)


def _observations(ir: str, names: set[str]) -> dict[str, str]:
    if not _TRIPLE.search(ir):
        return {}
    results = {}
    for cc, result, name, params in _DECL.findall(ir):
        if name not in names:
            continue
        # Require nonempty fixed arguments. An empty call does not tell
        # the two cleanup conventions apart. Skip varargs and byval.
        if result == "void":
            if not _SRET.fullmatch(params):
                continue
            result = "sret"
        elif not _ARGS.fullmatch(params):
            continue
        results[name] = ("stdcall" if cc else "cdecl") + " " + result
    return results


def record_i386_calls(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: DepManifest | None,
) -> None:
    if manifest is None or _TABLE in root or not headers:
        return
    # Avoid a compiler pass on other architectures. The IR triple and
    # both ELF headers must independently confirm the target.
    if not any(
        t == "-m32" or re.match(r"^(?:--?target=)?i[3-6]86-", t)
        for t in command(headers[0])
    ):
        return
    names = set()
    for n in ast_inner(root):
        if not isinstance(n, dict) or n.get("kind") != "FunctionDecl":
            continue
        name = n.get("name")
        if (
            isinstance(name, str)
            and _IDENT.fullmatch(name)
            and name == n.get("mangledName")
            and n.get("storageClass") != "static"
            and not n.get("variadic")
        ):
            names.add(name)
    if names:
        ir = address_ir(headers, command, manifest, sorted(names), cpp=False)
        if ir is not None:
            root[_TABLE] = _observations(ir, names)


def i386_metadata(root: dict[str, Any]) -> dict[str, str]:
    calls = root.get(_TABLE)
    if not isinstance(calls, dict):
        return {}
    return {
        CLANG_I386_CALL_PREFIX + name: value
        for name, value in calls.items()
        if isinstance(name, str) and _IDENT.fullmatch(name) and isinstance(value, str)
    }
