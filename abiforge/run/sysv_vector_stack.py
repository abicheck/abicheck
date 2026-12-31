# SPDX-License-Identifier: Apache-2.0
"""Observe full-width vector lanes and actual stack alignment at a SysV call."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT
from abiforge.model.sysv_vector_stack import WIDTHS, Fixture, certified_fixtures
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _double
from abiforge.run.sysv_aggregate_return import _GNU_STACK

_FLAGS = {16: "-mno-avx", 32: "-mavx", 64: "-mavx512f"}
_REGISTERS = {16: ("movdqu", "xmm"), 32: ("vmovdqu", "ymm"), 64: ("vmovdqu64", "zmm")}


def _host_supports(width: int) -> bool:
    if width == 16:
        return True
    feature = "avx" if width == 32 else "avx512f"
    flags = [
        line.split(":", 1)[1].split()
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
        if line.startswith("flags") and ":" in line
    ]
    return bool(flags) and all(feature in core for core in flags)


def _entry(width: int, capture: int) -> str:
    opcode, register = _REGISTERS[width]
    return "\n".join(
        (
            ".text",
            ".type inspect, @function",
            "inspect:",
            "leaq 8(%rsp), %rax",
            "movq %rax, stack_base(%rip)",
            *(
                f"{opcode} %{register}{i}, vectors+{64 * i}(%rip)"
                for i in range(SSE_LIMIT)
            ),
            *(
                f"movq {8 + 8 * i}(%rsp), %rax\nmovq %rax, memory+{8 * i}(%rip)"
                for i in range(capture)
            ),
            "ret",
            ".size inspect, .-inspect",
            "",
        )
    )


def _words(locations: tuple[str, ...], count: int) -> list[str]:
    if len(locations) == 1 and locations[0].startswith("x"):
        return [f"vectors[{locations[0][1:]}][{i}]" for i in range(count)]
    return [f"memory[{location[1:]}]" for location in locations]


def _case(
    f: Fixture, index: int, *, mixed_x87: bool
) -> tuple[str, str, list[int], int]:
    places, alignment, _ = f.trace(mixed_x87=mixed_x87)
    ints = GP_LIMIT + f.stack
    operands = [
        *(["unsigned long"] * ints),
        *(["double"] * f.sse),
        f"V{f.first}",
        *(["long double"] if mixed_x87 else []),
        f"V{f.second}",
        "unsigned long",
        "double",
        "struct Padding",
    ]
    name = f"observe_{index}"
    a = list(range(101, 101 + f.first // 8))
    b = list(range(201, 201 + f.second // 8))
    declarations = (
        f"V{f.first} first = {{{', '.join(map(str, a))}}}; "
        f"V{f.second} second = {{{', '.join(map(str, b))}}}; "
    )
    values = [
        *(["1UL"] * GP_LIMIT),
        *(f"{i}UL" for i in range(301, 301 + f.stack)),
        *(["2.5"] * f.sse),
        "first",
        *(["1.0L"] if mixed_x87 else []),
        "second",
        "401UL",
        "17.5",
        "padding",
    ]
    first, *middle, second, tail_int, tail_fp = places
    extended = _words(middle[0], 2) if middle else []
    if extended:
        # The upper six bytes of the second eightbyte are padding.
        extended[-1] = f"({extended[-1]} & 0xffffUL)"
    observed = [
        "stack_base",
        *(f"memory[{i}]" for i in range(f.stack)),
        *_words(first, len(a)),
        *extended,
        *_words(second, len(b)),
        *_words(tail_int, 1),
        *_words(tail_fp, 1),
    ]
    output = "%lx " * len(observed) + r"\n"
    body = (
        f"{{ {declarations}{name}({', '.join(values)}); "
        f'printf("{output}", {", ".join(observed)}); }}'
    )
    return (
        f"void {name}({', '.join(operands)});",
        body,
        [
            *range(301, 301 + f.stack),
            *a,
            *([1 << 63, 0x3FFF] if mixed_x87 else []),
            *b,
            401,
            _double(17.5),
        ],
        alignment,
    )


def _compiler_alignment(executable: Path) -> int:
    """Recognize an emitted stack realignment when the host lacks the ISA."""
    machine = subprocess.check_output(
        ["objdump", "--disassemble=main", executable], text=True, timeout=20
    )
    masks = re.findall(r"\bandq?\s+\$0x([0-9a-f]+),\s*%rsp\b", machine)
    boundaries = ((-int(mask, 16)) % (1 << 64) for mask in masks)
    return max((n for n in boundaries if n and n & (n - 1) == 0), default=0)


def _replay_width(
    root: Path,
    compiler: str,
    language: str,
    width: int,
    fixtures: tuple[Fixture, ...],
    *,
    mixed_x87: bool,
) -> tuple[int, int | None]:
    capture = max(f.trace(mixed_x87=mixed_x87)[2].stack for f in fixtures)
    cases = [_case(f, i, mixed_x87=mixed_x87) for i, f in enumerate(fixtures)]
    types = "\n".join(
        f"typedef unsigned long V{w} __attribute__((vector_size({w})));"
        for w in WIDTHS
        if w <= width
    )
    declarations = "\n".join(case[0] for case in cases)
    calls = "\n".join(case[1] for case in cases)
    suffix = "cpp" if language.startswith("c++") else "c"
    source = root / f"calls-{width}.{suffix}"
    source.write_text(
        "#include <stdio.h>\n"
        f"{types}\nstruct Padding {{ unsigned long words[{capture}]; }};\n"
        '#ifdef __cplusplus\nextern "C" {\n#endif\n'
        f"{declarations}\n"
        "#ifdef __cplusplus\n}\n#endif\n"
        f"unsigned long stack_base, vectors[8][8], memory[{capture}];\n"
        f"int main(void) {{ struct Padding padding = {{{{0}}}};\n{calls}\nreturn 0; }}\n",
        encoding="utf-8",
    )
    assembly = root / f"entry-{width}.S"
    aliases = "".join(
        f".globl observe_{i}\n.set observe_{i}, inspect\n" for i in range(len(cases))
    )
    assembly.write_text(_entry(width, capture) + aliases + _GNU_STACK, encoding="utf-8")
    executable = root / f"observe-{width}"
    subprocess.run(
        [
            compiler,
            f"-std={language}",
            "-O1",
            _FLAGS[width],
            source,
            assembly,
            "-o",
            executable,
        ],
        check=True,
        timeout=120,
    )
    if not _host_supports(width):
        alignment = _compiler_alignment(executable)
        if alignment < width:
            raise ValueError(
                f"{compiler} {language}: missing {width}-byte stack realignment"
            )
        return 0, alignment
    output = subprocess.check_output([executable], text=True, timeout=20).splitlines()
    for f, (_, _, expected, alignment), line in zip(
        fixtures, cases, output, strict=True
    ):
        base, *observed = (int(part, 16) for part in line.split())
        if base % alignment or observed != expected:
            raise ValueError(
                f"{compiler} {language} {f}: expected alignment {alignment} and {expected}, "
                f"observed remainder {base % alignment} and {observed}"
            )
    return len(cases), None


def replay(
    root: Path, compiler: str, language: str, *, mixed_x87: bool = False
) -> dict[str, object]:
    if language not in {"c17", "c++17", "c++20"}:
        raise ValueError(f"unsupported language: {language}")
    fixtures = certified_fixtures(mixed_x87=mixed_x87)
    root.mkdir()
    by_width = {
        width: tuple(f for f in fixtures if max(f.first, f.second) == width)
        for width in WIDTHS
    }
    receipts = {
        str(width): _replay_width(
            root, compiler, language, width, cases, mixed_x87=mixed_x87
        )
        for width, cases in by_width.items()
    }
    return {
        "compiler": compiler,
        "language": language,
        "compiled": len(fixtures),
        "checks": {width: checks for width, (checks, _) in receipts.items()},
        "static_alignment": {
            width: alignment
            for width, (_, alignment) in receipts.items()
            if alignment is not None
        },
    }


def _mixed_evidence(root: Path, old: Path, new: Path, compiler: str) -> dict[str, str]:
    from abiforge.run.sysv_cxx_layout_input_profiles import _allocated, _compare_profile

    for provider in (old, new):
        debug = provider / "debug.so"
        subprocess.run(
            [
                compiler,
                "-std=c17",
                "-O2",
                "-g",
                "-shared",
                "-fPIC",
                "-mavx",
                "-nostdlib",
                "-fcf-protection=none",
                "pilot.c",
                "-o",
                debug.name,
            ],
            cwd=provider,
            check=True,
            timeout=30,
        )
        if _allocated(debug) != _allocated(provider / "libpilot.so"):
            raise ValueError("mixed vector/x87 debug build changed loaded sections")
    levels = {
        level: _compare_profile(
            root / level,
            "c17",
            (old, []),
            (new, []),
            flags,
            stripped_name="libpilot.so",
        )
        for level, flags in (
            ("L1", (True, False, True, False)),
            ("L2", (False, True, False, True)),
        )
    }
    l1, l2 = levels["L1"], levels["L2"]
    if any(row.get("verdict") != "BREAKING" for row in levels.values()) or (
        l1["findings"] == l2["findings"]
    ):
        raise ValueError(f"mixed vector/x87 evidence floors changed: {levels}")
    return {"verdict_floor": "L1", "exact_header_diagnostic_floor": "L2"}


def compare_vector(
    root: Path, compiler: str, frontend: str, *, mixed_x87: bool = False
) -> dict[str, object]:
    """Replace a register vector with a stack-only record of the same layout."""
    root.mkdir()
    old, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    control_compiler = {"gcc": "clang", "clang": "gcc"}[compiler]
    for provider in (old, replacement, control):
        shape = (
            "typedef struct __attribute__((aligned(32))) { unsigned long words[4]; } Value;"
            if provider == replacement
            else "typedef unsigned long Value __attribute__((vector_size(32)));"
        )
        tail = ", long double wide, struct Padding cushion" if mixed_x87 else ""
        signature = f"int receive(Value value, struct Padding padding{tail})"
        header = (
            f"{shape}\nstruct Padding {{ unsigned long words[8]; }};\n{signature};\n"
        )
        word = "value.words[0]" if provider == replacement else "value[0]"
        storage = "volatile int" if provider == control else "int"
        check = "if (wide != 1.0L) return 37; " if mixed_x87 else ""
        _build(
            provider,
            Source(
                header,
                '#include "api.h"\n'
                '_Static_assert(sizeof(Value) == 32 && _Alignof(Value) == 32, "same layout");\n'
                f"{signature} {{ {check}{storage} result = (int){word}; return result; }}\n",
            ),
            compiler=control_compiler if provider == control else compiler,
            # Keep CRT dependencies and default CET flags out of the
            # cross-compiler control for the vector calling convention.
            extra_flags=("-mavx", "-nostdlib", "-fcf-protection=none"),
        )
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("vector control did not change provider bytes")
    tail = ", 1.0L, cushion" if mixed_x87 else ""
    cushion = "struct Padding cushion = {{0}}; " if mixed_x87 else ""
    (old / "client.c").write_text(
        '#include "api.h"\n'
        "int main(void) { Value value = {11, 0, 0, 0}; "
        f"struct Padding sentinel = {{{{23}}}}; {cushion}return receive(value, sentinel{tail}); }}\n",
        encoding="utf-8",
    )
    executable = (old / "client").resolve()
    subprocess.run(
        [
            compiler,
            "-std=c17",
            "-O1",
            "-mavx",
            "client.c",
            "./libpilot.so",
            "-o",
            executable,
        ],
        cwd=old,
        check=True,
        timeout=30,
    )
    exits = (
        [
            subprocess.run([executable], cwd=provider, timeout=10).returncode
            for provider in (old, replacement, control)
        ]
        if _host_supports(32)
        else None
    )
    if exits is not None and exits != [11, 37 if mixed_x87 else 23, 11]:
        raise ValueError(f"unexpected frozen vector client outcomes: {exits}")
    l0 = _scan(old, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(old, control, frontend, PROFILES["L0"], False)
    broken = _scan(old, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    visible = any(
        f.kind == "TYPEDEF_BASE_CHANGED"
        and f.symbol == "Value"
        and "receive" in f.affected_symbols
        for f in broken.findings
    )
    if l0 != l0_control or l0.findings or broken.verdict != "BREAKING" or not visible:
        raise ValueError(f"unexpected vector evidence: {l0}, {l0_control}, {broken}")
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected vector control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": broken.verdict,
        "control": neutral.verdict,
        "control_compiler": control_compiler,
        "frozen_exits": exits,
        "findings": sorted(broken.kinds),
        **(_mixed_evidence(root, old, replacement, compiler) if mixed_x87 else {}),
    }
