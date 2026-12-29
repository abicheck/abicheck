# SPDX-License-Identifier: Apache-2.0
"""Exercise caller-provided storage for aligned SysV MEMORY results."""

from __future__ import annotations

import csv
import json
import subprocess
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.sysv_aggregate_return import _GNU_STACK
from abiforge.run.sysv_overaligned_records import ALIGNMENTS

WITNESS = "sysv-aligned-hidden-result-storage"
EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_aligned_results.csv"
)


@dataclass(frozen=True)
class Fixture:
    old: int
    new: int
    phase: int

    @property
    def accepts(self) -> bool:
        return self.phase % self.new == 0

    def row(self) -> list[str]:
        return [
            str(self.old),
            str(self.new),
            str(self.phase),
            "accept" if self.accepts else "reject",
        ]


def certified_fixtures(*, compact: bool = False) -> tuple[Fixture, ...]:
    full = tuple(
        Fixture(old, new, phase)
        for old, new, phase in product(ALIGNMENTS, ALIGNMENTS, range(0, 64, 16))
        if phase % old == 0
    )
    basis = tuple(
        f for f in full if f.phase == 0 or (f.phase == f.old and not f.accepts)
    )
    for path, rows in (
        (EXPORT, full),
        (EXPORT.with_stem(f"{EXPORT.stem}_basis"), basis),
    ):
        with path.open(newline="", encoding="utf-8") as stream:
            if list(csv.reader(stream)) != [f.row() for f in rows]:
                raise ValueError(f"{path}: result-storage cases differ from Lean")
    return basis if compact else full


def _guard(name: str, alignment: int, *, control: bool = False) -> str:
    """Check the actual hidden pointer without performing a misaligned store."""
    return "\n".join(
        (
            ".text",
            f".globl {name}",
            f".type {name},@function",
            f"{name}:",
            *(("nop",) if control else ()),
            "movq %rdi, %rax",
            "cmpq $79, %rsi",
            f"jne .L{name}_bad_args",
            "movq %xmm0, %rdx",
            "movabsq $0x4037000000000000, %rcx",
            "cmpq %rcx, %rdx",
            f"jne .L{name}_bad_args",
            f"testq ${alignment - 1}, %rax",
            f"jne .L{name}_bad_alignment",
            *(f"movq ${17 + i}, {8 * i}(%rdi)" for i in range(8)),
            "ret",
            f".L{name}_bad_alignment:",
            # The fixtures always supply at least a 16-byte aligned address.
            "movq $29, (%rdi)",
            "ret",
            f".L{name}_bad_args:",
            "movq $99, (%rdi)",
            "ret",
            f".size {name},.-{name}",
            "",
        )
    )


def _caller(name: str, target: str, phase: int) -> str:
    return "\n".join(
        (
            ".text",
            f".globl {name}",
            f".type {name},@function",
            f"{name}:",
            "pushq %r12",
            "movq %rsp, %r12",
            "andq $-64, %rsp",
            "subq $128, %rsp",
            f"leaq {phase}(%rsp), %rdi",
            "movq $79, %rsi",
            "movabsq $0x4037000000000000, %rax",
            "movq %rax, %xmm0",
            f"call *{target}@GOTPCREL(%rip)",
            f"leaq {phase}(%rsp), %rdx",
            "cmpq %rdx, %rax",
            f"jne .L{name}_bad_return",
            "movl (%rdx), %eax",
            f"jmp .L{name}_done",
            f".L{name}_bad_return:",
            "movl $98, %eax",
            f".L{name}_done:",
            "movq %r12, %rsp",
            "popq %r12",
            "ret",
            f".size {name},.-{name}",
            "",
        )
    )


def replay(
    root: Path, compiler: str, language: str, *, compact: bool = False
) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    cases = certified_fixtures(compact=compact)
    declarations: list[str] = []
    calls: list[str] = []
    providers: list[str] = []
    for index, alignment in enumerate(ALIGNMENTS):
        tag = f"struct Result{alignment}"
        declarations.extend(
            (
                f"{tag} {{ unsigned long words[8] __attribute__((aligned({alignment}))); }};",
                f'CHECK(sizeof({tag}) == 64 && ALIGN({tag}) == {alignment}, "shape");',
                f"{tag} produce_{alignment}(unsigned long, double);",
                f"int observe_compiled_{alignment}(void);",
            )
        )
        calls.extend(
            (
                f"{{ {tag} result = produce_{alignment}(79, 23.0);",
                f"for (unsigned i = 0; i < 8; ++i) if (result.words[i] != 17 + i) return {index + 1}; }}",
                f"if (observe_compiled_{alignment}() != 17) return {index + 1};",
            )
        )
        providers.extend(
            (
                f"{tag} {{ unsigned long words[8] __attribute__((aligned({alignment}))); }};",
                f"{tag} produce_compiled_{alignment}(unsigned long seed, double marker) {{ "
                f"{tag} result = {{{{0}}}}; result.words[0] = seed == 79 && marker == 23.0 ? 17 : 99;"
                " return result; }",
            )
        )
    for index, case in enumerate(cases):
        declarations.append(f"int observe_{index}(void);")
        calls.append(
            f"if (observe_{index}() != {17 if case.accepts else 29}) return {index + 4};"
        )
    source = root / ("probe.cpp" if language == "c++17" else "probe.c")
    source.write_text(
        "\n".join(
            (
                "#ifdef __cplusplus",
                "#define CHECK static_assert",
                "#define ALIGN alignof",
                'extern "C" {',
                "#else",
                "#define CHECK _Static_assert",
                "#define ALIGN _Alignof",
                "#endif",
                *declarations,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                "int main(void) {",
                *calls,
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    provider = root / f"provider{source.suffix}"
    provider.write_text(
        "\n".join(
            (
                "#ifdef __cplusplus",
                'extern "C" {',
                "#endif",
                *providers,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                "",
            )
        ),
        encoding="utf-8",
    )
    assembly = root / "observe.S"
    assembly.write_text(
        "\n".join(
            (
                *(_guard(f"produce_{a}", a) for a in ALIGNMENTS),
                *(
                    _caller(f"observe_compiled_{a}", f"produce_compiled_{a}", 0)
                    for a in ALIGNMENTS
                ),
                *(
                    _caller(f"observe_{i}", f"produce_{case.new}", case.phase)
                    for i, case in enumerate(cases)
                ),
                _GNU_STACK,
            )
        ),
        encoding="utf-8",
    )
    executable = root / "probe"
    subprocess.run(
        [
            compiler,
            f"-std={language}",
            "-O2",
            source,
            provider,
            assembly,
            "-o",
            executable,
        ],
        check=True,
        timeout=45,
    )
    result = subprocess.run([executable], check=False, timeout=10)
    if result.returncode:
        raise ValueError(
            f"{compiler} {language}: result-storage probe failed at case {result.returncode}"
        )
    return {
        "compiler": compiler,
        "language": language,
        "native_callers": len(ALIGNMENTS),
        "native_callees": len(ALIGNMENTS),
        "frozen_phases": len(cases),
        "rejections": sum(not f.accepts for f in cases),
    }


def _provider(alignment: int, *, control: bool = False) -> Source:
    return Source(
        f"struct Result {{ _Alignas({alignment}) unsigned long words[8]; }};\n"
        "struct Result produce(unsigned long seed, double marker);\n",
        '#include "api.h"\n'
        '_Static_assert(sizeof(struct Result) == 64, "fixed extent");\n'
        f"__asm__({json.dumps(_guard('produce', alignment, control=control))});\n",
    )


def compare_alignment(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    root.mkdir()
    old, new, control = (root / name for name in ("released", "replacement", "control"))
    for folder, candidate in (
        (old, _provider(16)),
        (new, _provider(64)),
        (control, _provider(16, control=True)),
    ):
        _build(folder, candidate, compiler=compiler)
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("aligned result control did not change provider bytes")
    cases = (
        (
            old,
            "observe",
            f"int observe(void);\n__asm__({json.dumps(_caller('observe', 'produce', 16))});\n"
            "int main(void) { return observe(); }\n",
        ),
        (
            new,
            "recompiled",
            '#include "api.h"\n'
            "int main(void) { struct Result r = produce(79, 23.0); return r.words[0]; }\n",
        ),
    )
    for folder, name, source in cases:
        (folder / f"{name}.c").write_text(source, encoding="utf-8")
        subprocess.run(
            [compiler, "-std=c17", "-O2", f"{name}.c", "./libpilot.so", "-o", name],
            cwd=folder,
            check=True,
            timeout=30,
        )
    observed = [
        subprocess.run([(old / "observe").resolve()], cwd=folder, timeout=10).returncode
        for folder in (old, new, control)
    ]
    recompiled = subprocess.run(
        [(new / "recompiled").resolve()], cwd=new, timeout=10
    ).returncode
    if observed != [17, 29, 17] or recompiled != 17:
        raise ValueError(
            f"unexpected result buffer outcomes {observed}, rebuilt {recompiled}"
        )
    elf = _scan(old, new, frontend, PROFILES["L0"], False)
    headers = _scan(old, new, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    alignment = [
        (f.old_value, f.new_value)
        for f in headers.findings
        if f.kind == "TYPE_ALIGNMENT_CHANGED" and f.symbol == "Result"
    ]
    if (elf.verdict, headers.verdict, neutral.verdict) != (
        "NO_CHANGE",
        "BREAKING",
        "NO_CHANGE",
    ) or (elf.findings or neutral.findings or alignment != [("128", "512")]):
        raise ValueError(
            f"unexpected result alignment evidence {elf}, {headers}, {neutral}"
        )
    return {
        "L0": elf.verdict,
        "L2": headers.verdict,
        "control": neutral.verdict,
        "frozen_exits": observed,
        "recompiled_exit": recompiled,
        "alignment_bits": alignment,
    }
