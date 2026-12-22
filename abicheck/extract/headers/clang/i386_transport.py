# SPDX-License-Identifier: Apache-2.0
"""Observe register arguments, returns and callee cleanup in Clang's i386 C declarations."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....model.call_interface import CLANG_I386_CALL_PREFIX
from ....model.call_transport import I386Call
from ...cache_dep_manifest import DepManifest
from .address_probe import address_ir
from .ast_inner import ast_inner

_TABLE = "_abicheck_i386_calls"
_IDENT = re.compile(r"[a-zA-Z_]\w*", re.ASCII)
_TRIPLE = re.compile(r'^target triple = "i[3-6]86-[^"\n]*\blinux\b[^"\n]*"$', re.M)
_DECL = re.compile(
    r"^declare (x86_stdcallcc )?(?:noundef )?(i32|i64|ptr|void) @([a-zA-Z_]\w*)\((.*)\)(?: #\d+)?$",
    re.M,
)
_ARG = re.compile(r"(i32|ptr)( inreg)?(?: noundef)?")
_SRET = re.compile(
    r"ptr (?:dead_on_unwind )?(?:writable )?sret\(%struct\.\w+\) align [1248], (.+)"
)


def _transport(cc: str, result: str, params: str) -> str | None:
    # Do not infer stack use from the requested -mregparm value. A one-arg
    # function, for example, has the same ABI with settings 1, 2 and 3.
    hidden = _SRET.fullmatch(params)
    if hidden and result == "void":
        params = hidden[1]
        result = "sret"
    arguments = params.split(", ")
    registers = 0
    for index, operand in enumerate(arguments):
        arg = _ARG.fullmatch(operand)
        if not arg:
            return None
        if arg[2]:
            if registers != index or registers == 3 or hidden:
                return None
            registers += 1
    # Caller vs callee cleanup only matters when there is a stack slot.
    cleanup = "stdcall" if cc and registers < len(arguments) else "cdecl"
    return I386Call(cleanup, result, registers).encode()


def _observations(ir: str, names: set[str]) -> dict[str, str]:
    if not _TRIPLE.search(ir):
        return {}
    results = {}
    for cc, result, name, params in _DECL.findall(ir):
        if name in names and (value := _transport(cc, result, params)):
            results[name] = value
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
