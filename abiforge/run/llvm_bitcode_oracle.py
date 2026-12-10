# SPDX-License-Identifier: Apache-2.0
"""Cross-check LLVM bitcode function and kernel names with two LLVM tools."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any

from abiforge.checkers.tools import run_tool

_DEFINITION = re.compile(
    r'^define (?P<attributes>[^@\n]+)@(?P<name>"(?:[^"\\]|\\[a-fA-F0-9]{2})*"|[-A-Za-z0-9$._]+)\('
)
_TRIPLE = re.compile(r'^target triple = "([^"]+)"$', re.MULTILINE)
_KERNEL_CONVENTIONS = frozenset({"spir_kernel", "ptx_kernel", "amdgpu_kernel"})


def _inventory(text: str) -> tuple[set[str], set[str]]:
    functions: set[str] = set()
    kernels: set[str] = set()
    for line in text.splitlines():
        if not line.startswith("define "):
            continue
        definition = _DEFINITION.match(line)
        if definition is None:
            raise ValueError("unrecognized LLVM function definition")
        name = definition["name"]
        functions.add(name)
        if _KERNEL_CONVENTIONS.intersection(definition["attributes"].split()):
            kernels.add(name)
    return functions, kernels


def cross_check(
    path: Path,
    out: Path,
    *,
    clang: str = "clang",
    llvm_link: str = "llvm-link",
    llvm_dis: str | None = None,
    timeout: float = 60,
) -> dict[str, Any]:
    """Return agreement, disagreement, or a per-tool refusal for one module."""
    path = path.resolve()
    reader = "llvm_dis" if llvm_dis else "llvm_link"
    tools = {
        "clang": (clang, ["-S", "-emit-llvm", "-x", "ir", "-o", "-", str(path)]),
        reader: (llvm_dis, [str(path), "-o", "-"])
        if llvm_dis
        else (llvm_link, ["-S", str(path), "-o", "-"]),
    }
    observations: dict[str, dict[str, Any]] = {}
    inventories = {}
    target = None
    for name, (tool, args) in tools.items():
        executable = shutil.which(tool)
        if executable is None:
            observations[name] = {"status": "unavailable", "tool": tool}
            continue
        output = out / f"{name}.ll"
        step = run_tool([executable, *args], output, timeout=timeout)
        if step.exit != 0:
            observations[name] = {
                "status": "timeout" if step.timed_out else "refused",
                "step": step.to_json(),
            }
            continue
        ir = output.read_text(encoding="utf-8")
        if not ir.strip():
            observations[name] = {
                "status": "unparsed",
                "reason": "decoder emitted no LLVM IR",
            }
            continue
        try:
            functions, kernels = _inventory(ir)
        except ValueError as error:
            observations[name] = {"status": "unparsed", "reason": str(error)}
            continue
        inventories[name] = (functions, kernels)
        observations[name] = {
            "status": "read",
            "functions": len(functions),
            "kernels": len(kernels),
            "step": step.to_json(),
        }
        if name == reader and (match := _TRIPLE.search(ir)) is not None:
            target = match[1]

    result: dict[str, Any] = {
        "status": "incomplete",
        "target": target,
        "tools": observations,
    }
    if len(inventories) != len(tools):
        return result

    clang_functions, clang_kernels = inventories["clang"]
    reader_functions, reader_kernels = inventories[reader]
    if (clang_functions, clang_kernels) == (reader_functions, reader_kernels):
        result.update(
            status="agreed",
            functions=sorted(reader_functions),
            kernels=sorted(reader_kernels),
        )
    else:
        result.update(
            status="disagreed",
            clang_only_functions=sorted(clang_functions - reader_functions),
            clang_only_kernels=sorted(clang_kernels - reader_kernels),
        )
        result[f"{reader}_only_functions"] = sorted(reader_functions - clang_functions)
        result[f"{reader}_only_kernels"] = sorted(reader_kernels - clang_kernels)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bitcode", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--clang", default="clang")
    reader = parser.add_mutually_exclusive_group()
    reader.add_argument("--llvm-link", default="llvm-link")
    reader.add_argument(
        "--llvm-dis", help="Use a disassembler for the second inventory"
    )
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = cross_check(
        args.bitcode,
        args.out,
        clang=args.clang,
        llvm_link=args.llvm_link,
        llvm_dis=args.llvm_dis,
        timeout=args.timeout,
    )
    (args.out / "receipt.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return 0 if result["status"] == "agreed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
