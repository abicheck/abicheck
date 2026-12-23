# SPDX-License-Identifier: Apache-2.0
"""Source and independent observations for a native C ABI fixture."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Probe:
    header: str
    body: str
    client: str = "int main(void) { return witness(); }\n"
    # For incompatible call signatures, inspect the compiler's lowering.
    # The frozen caller only invokes the stable witness function.
    ir_check: tuple[str, str, bool] | None = None
    flags: tuple[str, ...] = ()
    asm_check: str | None = None
    witness_declaration: str = "int witness(void);"
    additional_ir_checks: tuple[tuple[str, str, bool], ...] = ()


def frozen_register_client(
    before: tuple[str, ...], after: tuple[str, ...], *, stack_bytes: int = 8
) -> str:
    """Observe the callee's registers with the original ABI's call site."""
    instructions = (
        ".text",
        ".globl observe",
        "observe:",
        f"subq ${stack_bytes}, %rsp",
        *before,
        "call *entry@GOTPCREL(%rip)",
        *after,
        f"addq ${stack_bytes}, %rsp",
        "ret",
    )
    # The eager GOT call avoids any register changes by the lazy PLT resolver.
    asm = "\n".join(f'    "{instruction}\\n"' for instruction in instructions)
    return (
        f"int observe(void);\n__asm__(\n{asm});\n"
        "int main(void) { return observe(); }\n"
    )


def compiler_witness(
    folder: Path,
    cc: str,
    standard: str,
    options: tuple[str, ...],
    probe: Probe,
) -> dict[str, str]:
    checks = ((probe.ir_check,) if probe.ir_check else ()) + probe.additional_ir_checks
    if not checks and probe.asm_check is None:
        return {}
    cmd = [cc, f"-std={standard}", "-S", *options, "api.c", "-o", "-"]
    result: dict[str, str] = {}
    if checks:
        ir = subprocess.check_output([*cmd, "-emit-llvm"], cwd=folder, text=True)
    for index, (name, pattern, expected) in enumerate(checks):
        definition = re.search(
            rf"^define [^\n]*@{name}\([^\n]*\n.*?^}}", ir, re.M | re.S
        )
        if (
            definition is None
            or bool(re.search(pattern, definition[0], re.M)) != expected
        ):
            raise ValueError(
                f"{folder}: compiler IR did not establish {name}: {pattern}"
            )
        result["llvm_definition" if index == 0 else f"llvm_definition_{name}"] = (
            definition[0]
        )
    if probe.asm_check is not None:
        asm = subprocess.check_output(cmd, cwd=folder, text=True)
        entry = re.search(r"^entry:.*?(?=^[ \t]*[.]size[ \t]+entry,)", asm, re.M | re.S)
        if entry is None or not re.search(probe.asm_check, entry[0], re.M):
            raise ValueError(f"{folder}: assembly did not establish {probe.asm_check}")
        result["assembly"] = entry[0]
    return result
