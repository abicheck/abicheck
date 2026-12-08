# SPDX-License-Identifier: Apache-2.0
"""Exercise the ABI of separately packaged device functions with a frozen caller."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from abiforge.run import sycl_mixed_opencl, sycl_recursive_spirv
from abiforge.run.sycl_dpcpp import _compile, _run
from abiforge.run.sycl_mixed_opencl import (
    _CONSUMER,
    _DEVICE_REQUIREMENTS,
    _KERNEL,
    FUNCTION_KIND,
    _compare_libraries,
    _link_wrapped_library,
    _llvm_tools,
    _opencl_payload,
    _wrapper_command,
)
from abiforge.run.sycl_toolchains import SyclToolchain, record


@dataclass(frozen=True)
class Replacement:
    name: str
    source: str
    signature: str = ""
    failure: str = ""


@dataclass(frozen=True)
class Case:
    name: str
    caller_declaration: str
    caller_body: str
    original: str
    old_signature: str
    replacements: tuple[Replacement, ...]
    result: int = 14
    preamble: str = ""
    caller_assembly: str = ""


_CASE_PREFIX = "separately_linked_opencl_c_function"
_PAIR = "typedef struct { int x; int y; } Pair;\n"
_SCALAR = Case(
    "scalar",
    "int twice(int);",
    "*out = twice(seed);",
    "int twice(int x) { return 2 * x; }",
    "i32 (i32)",
    (
        Replacement(
            "argument",
            "int twice(float x) { return 2 * x; }",
            "i32 (f32)",
            "different signature",
        ),
        Replacement(
            "return",
            "float twice(int x) { return 2.0f * x; }",
            "f32 (i32)",
            "device value:",
        ),
        Replacement("body", "int twice(int x) { return x + x + (x == 3); }"),
    ),
)
_POINTER = Case(
    "pointer",
    "int twice(__global int *);",
    "*out = seed; *out = twice(out);",
    "int twice(__global int *p) { return 2 * *p; }",
    "i32 (ptr64[5]<i32>)",
    (
        Replacement(
            "element",
            "int twice(__global float *p) { return 2 * *p; }",
            "i32 (ptr64[5]<f32>)",
            "device value:",
        ),
        Replacement(
            "address_space",
            "int twice(__constant int *p) { return 2 * *p; }",
            "i32 (ptr64[0]<i32>)",
            "incompatible address space",
        ),
        Replacement(
            "qualifier", "int twice(__global const int *p) { return *p + *p; }"
        ),
    ),
)
_RECORD = Case(
    "record",
    "int twice(__private Pair *);",
    "Pair p = {seed, seed}; int x = twice(&p); *out = x + p.x;",
    "int twice(__private Pair *p) { p->x *= 2; return p->x + p->y; }",
    "i32 (ptr64[7]<{i32, i32}>)",
    (
        Replacement(
            "by_value",
            "int twice(Pair p) { p.x *= 2; return p.x + p.y; }",
            "i32 (byval({i32, i32}) align=4)",
            "device value:",
        ),
        Replacement(
            "body", "int twice(__private Pair *p) { p->x += p->x; return p->x + p->y; }"
        ),
    ),
    result=35,
    preamble=_PAIR,
)
_RECORD_RETURN = Case(
    "record_return",
    "Pair twice(int);",
    "Pair p = twice(seed); *out = p.x + p.y;",
    "Pair twice(int x) { return (Pair){2 * x, x}; }",
    "void (ptr64[7]<{i32, i32}>, i32)",
    (
        Replacement(
            "element",
            "typedef struct { float x; int y; } ReturnedPair; "
            "ReturnedPair twice(int x) { return (ReturnedPair){2.0f * x, x}; }",
            "void (ptr64[7]<{f32, i32}>, i32)",
            "device value:",
        ),
        Replacement(
            "output_pointer",
            "void twice(__private Pair *p, int x) { p->x = 2 * x; p->y = x; }",
        ),
    ),
    result=21,
    preamble=_PAIR,
)
_RECURSIVE_RECORD = Case(
    "recursive_record",
    "",
    "",
    sycl_recursive_spirv.provider(),
    "i32 (ptr64[7]<{i32, ref[-2]}>)",
    (
        Replacement(
            "element",
            sycl_recursive_spirv.provider(floating=True),
            "i32 (ptr64[7]<{f32, ref[-2]}>)",
            "device value:",
        ),
        Replacement("body", sycl_recursive_spirv.provider(reverse=True)),
    ),
    caller_assembly=sycl_recursive_spirv.CALLER,
)
CASES = (_SCALAR, _POINTER, _RECORD, _RECORD_RETURN, _RECURSIVE_RECORD)


def unavailable(toolchain: SyclToolchain, case: Case) -> str | None:
    if reason := sycl_mixed_opencl.unavailable(toolchain):
        return reason
    if case.caller_assembly and not shutil.which("spirv-as"):
        return "needs the SPIR-V Tools assembler for recursive device types"
    return None


def _cell_name(case: Case, replacement: Replacement) -> str:
    return f"{_CASE_PREFIX}_{case.name}_{replacement.name}"


def declared_edits() -> tuple[str, ...]:
    return tuple(
        _cell_name(case, replacement)
        for case in CASES
        for replacement in case.replacements
        if replacement.signature
    )


def record_unavailable(toolchain: SyclToolchain, case: Case, reason: str) -> None:
    for replacement in case.replacements:
        record(
            toolchain,
            _cell_name(case, replacement),
            expected=(FUNCTION_KIND,) if replacement.signature else (),
            unavailable=reason,
        )


def _build_image(
    toolchain: SyclToolchain,
    llvm: Path,
    side: Path,
    source: str,
    *,
    provider: bool,
    assemble: bool = False,
) -> Path:
    side.mkdir()
    name, anchor, value = (
        ("provider", "provider_anchor", 23)
        if provider
        else ("caller", "mixed_anchor", 17)
    )
    (side / "api.h").write_text(f'extern "C" int {anchor}();\n')
    (side / "anchor.cpp").write_text(
        f'#include "api.h"\nextern "C" int {anchor}() {{ return {value}; }}\n'
    )
    (side / "entries.txt").write_text(f"{'twice' if provider else _KERNEL}\n")
    direction = "exported" if provider else "imported"
    (side / "properties.txt").write_text(
        f"{_DEVICE_REQUIREMENTS}[SYCL/{direction} symbols]\ntwice=1|1\n"
    )
    if assemble:
        (side / "image.spvasm").write_text(source)
        _compile(
            [
                "spirv-as",
                "--target-env",
                "opencl2.2",
                "image.spvasm",
                "-o",
                "image.spv",
            ],
            side,
        )
        image = side / "image.spv"
    else:
        image = _opencl_payload(llvm, side, "image", source)
    return _link_wrapped_library(
        toolchain,
        llvm,
        side,
        [*_wrapper_command(llvm), str(image)],
        [image],
        library_name=f"lib{name}.so",
    )


def _build_frozen_consumer(
    toolchain: SyclToolchain, llvm: Path, root: Path, old: Path, case: Case
) -> Path:
    side = root / "caller"
    source = case.caller_assembly or (
        f"{case.preamble}{case.caller_declaration}\n"
        f"__kernel void {_KERNEL}(__global int *out, int seed) "
        f"{{ {case.caller_body} }}\n"
    )
    _build_image(
        toolchain,
        llvm,
        side,
        source,
        provider=False,
        assemble=bool(case.caller_assembly),
    )
    (side / "consumer.cpp").write_text(
        ('extern "C" int provider_anchor();\n' + _CONSUMER)
        .replace("KERNEL_NAME", _KERNEL)
        .replace("SCALAR", "int")
        .replace(
            "mixed_anchor() != 17", "mixed_anchor() != 17 || provider_anchor() != 23"
        )
        .replace("value != 14", f"value != {case.result}")
    )
    _compile(
        toolchain.command(
            "consumer.cpp",
            f"-L{side}",
            f"-Wl,-rpath,{side}",
            "-lcaller",
            f"-L{old.parent}",
            "-lprovider",
            "-o",
            "consumer",
        ),
        side,
    )
    return side / "consumer"


def judge(
    root: Path, toolchain: SyclToolchain, case: Case
) -> tuple[list[str], frozenset[str]]:
    root = root.resolve()
    llvm = _llvm_tools(toolchain)
    if llvm is None:
        raise RuntimeError("DPC++ offline-link tools are unavailable")
    assemble = bool(case.caller_assembly)
    old = _build_image(
        toolchain,
        llvm,
        root / "old",
        case.preamble + case.original,
        provider=True,
        assemble=assemble,
    )
    consumer = _build_frozen_consumer(toolchain, llvm, root, old, case)
    if (baseline := _run(consumer, old.parent, toolchain)) != "runs":
        return [f"frozen caller with original provider: {baseline}"], frozenset()
    problems = []
    produced: set[str] = set()
    for replacement in case.replacements:
        side = root / replacement.name
        new = _build_image(
            toolchain,
            llvm,
            side,
            case.preamble + replacement.source,
            provider=True,
            assemble=assemble,
        )
        expected = (
            (
                FUNCTION_KIND,
                "twice",
                "spir64",
                case.old_signature,
                replacement.signature,
            )
            if replacement.signature
            else None
        )
        issues, kinds, verdict = _compare_libraries(
            side, old, new, "BREAKING" if expected else "NO_CHANGE", expected
        )
        produced.update(kinds)
        result = _run(consumer, side, toolchain, expected_error=replacement.failure)
        if result != ("fails" if replacement.failure else "runs"):
            issues.append(f"frozen caller with replacement provider: {result}")
        record(
            toolchain,
            _cell_name(case, replacement),
            expected=(FUNCTION_KIND,) if expected else (),
            kinds=kinds,
            verdict=verdict,
            passed=not issues,
        )
        problems.extend(f"{replacement.name}: {issue}" for issue in issues)
    return problems, frozenset(produced)
