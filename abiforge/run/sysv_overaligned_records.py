# SPDX-License-Identifier: Apache-2.0
"""Replay aligned 64-byte record arguments and scalar or hidden-result calls."""

from __future__ import annotations

import csv
import subprocess
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.c_abi_l2_native import _fixed_stack_overaligned
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _double, _entry
from abiforge.run.sysv_aggregate_return import _GNU_STACK

WITNESS = "sysv-overaligned-record-stack-composition"
EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_overaligned_records.csv"
)
ALIGNMENTS = (16, 32, 64)


@dataclass(frozen=True)
class Fixture:
    spills: int
    first: int
    second: int

    @property
    def alignment(self) -> int:
        return max(self.first, self.second)

    def locations(self) -> tuple[int, int, int]:
        first = _align(self.spills, self.first)
        second = _align(first + 8, self.second)
        return first, second, second + 8

    def row(self) -> list[str]:
        first, second, tail = self.locations()
        return [
            str(self.spills),
            str(self.first),
            str(self.second),
            str(self.alignment),
            "+".join(f"m{i}" for i in range(first, first + 8)),
            "+".join(f"m{i}" for i in range(second, second + 8)),
            f"m{tail}",
            "x0",
        ]


def _align(slots: int, boundary: int) -> int:
    words = boundary // 8
    return (slots + words - 1) // words * words


def certified_fixtures(*, compact: bool = False) -> tuple[Fixture, ...]:
    fixtures = tuple(
        Fixture(*args) for args in product(range(8), ALIGNMENTS, ALIGNMENTS)
    )
    chosen = tuple(f for f in fixtures if f.spills < f.alignment // 8)
    basis = EXPORT.with_stem(f"{EXPORT.stem}_basis")
    for path, expected in ((EXPORT, fixtures), (basis, chosen)):
        with path.open(newline="", encoding="utf-8") as stream:
            if list(csv.reader(stream)) != [f.row() for f in expected]:
                raise ValueError(f"{path}: relative stack schedules differ from Lean")
    return chosen if compact else fixtures


def _case(f: Fixture, index: int, hidden: bool) -> tuple[str, str]:
    gp = 5 if hidden else 6
    first, second, trailing = f.locations()
    operands = ["unsigned long"] * (gp + f.spills) + [
        f"struct A{f.first}",
        f"struct A{f.second}",
        "unsigned long",
        "double",
        "struct Padding",
    ]
    name = f"observe_{index}"
    result = "struct Result" if hidden else "unsigned long"
    args = [f"{i}UL" for i in range(301, 301 + gp + f.spills)]
    args.extend(("first", "second", "401UL", "17.5", "padding"))
    checks = [f"stack_base % {f.alignment} == 0", f"saved[6] == {_double(17.5)}UL"]
    checks.extend(f"saved[{i + int(hidden)}] == {301 + i}UL" for i in range(gp))
    checks.extend(f"saved[{14 + i}] == {301 + gp + i}UL" for i in range(f.spills))
    checks.extend(f"saved[{14 + first + i}] == {101 + i}UL" for i in range(8))
    checks.extend(f"saved[{14 + second + i}] == {201 + i}UL" for i in range(8))
    checks.append(f"saved[{14 + trailing}] == 401UL")
    bound_result = (
        "observed.words[0] == 71 && observed.words[1] == 72 && observed.words[2] == 73"
        if hidden
        else "observed == 71"
    )
    body = (
        f"{{ struct A{f.first} first = {{{{101,102,103,104,105,106,107,108}}}}; "
        f"struct A{f.second} second = {{{{201,202,203,204,205,206,207,208}}}}; "
        f"{result} observed = {name}({', '.join(args)}); "
        f"if (!({bound_result} && {' && '.join(checks)})) return {index + 1}; }}"
    )
    return f"{result} {name}({', '.join(operands)});", body


def replay(
    root: Path, compiler: str, language: str, *, compact: bool = False
) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    fixtures = certified_fixtures(compact=compact)
    cases = [
        _case(f, i, hidden)
        for hidden, offset in ((False, 0), (True, len(fixtures)))
        for i, f in enumerate(fixtures, start=offset)
    ]
    capture = max(f.locations()[2] + 1 for f in fixtures)
    source = root / ("calls.cpp" if language == "c++17" else "calls.c")
    source.write_text(
        "\n".join(
            (
                "#ifdef __cplusplus",
                "#define ALIGN alignof",
                "#define CHECK static_assert",
                "#else",
                "#define ALIGN _Alignof",
                "#define CHECK _Static_assert",
                "#endif",
                *(
                    f"struct A{a} {{ unsigned long words[8] __attribute__((aligned({a}))); }};"
                    for a in ALIGNMENTS
                ),
                *(
                    f'CHECK(sizeof(struct A{a}) == 64 && ALIGN(struct A{a}) == {a}, "shape");'
                    for a in ALIGNMENTS
                ),
                f"struct Padding {{ unsigned long words[{capture}]; }};",
                "struct Result { unsigned long words[3]; };",
                "#ifdef __cplusplus",
                'extern "C" {',
                "#endif",
                f"unsigned long stack_base, saved[{14 + capture}];",
                *(decl for decl, _ in cases),
                "#ifdef __cplusplus",
                "}",
                "#endif",
                "int main(void) { struct Padding padding = {{0}};",
                *(body for _, body in cases),
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    wrapper = root / "observe.S"
    stack_base = ("leaq 8(%rsp), %rax", "movq %rax, stack_base(%rip)")
    hidden_result = (
        "movq $71, (%rdi)",
        "movq $72, 8(%rdi)",
        "movq $73, 16(%rdi)",
        "movq %rdi, %rax",
    )
    aliases = [
        f".globl observe_{i}\n.set observe_{i}, inspect_{'direct' if i < len(fixtures) else 'sret'}"
        for i in range(len(cases))
    ]
    wrapper.write_text(
        "\n".join(
            (
                _entry(
                    capture,
                    name="inspect_direct",
                    result=(*stack_base, "movq $71, %rax"),
                ),
                _entry(
                    capture, name="inspect_sret", result=(*stack_base, *hidden_result)
                ),
                *aliases,
                _GNU_STACK,
            )
        ),
        encoding="utf-8",
    )
    executable = root / "observe"
    subprocess.run(
        [compiler, f"-std={language}", "-O1", source, wrapper, "-o", executable],
        check=True,
        timeout=120,
    )
    run = subprocess.run([executable], check=False, timeout=15)
    if run.returncode:
        raise ValueError(
            f"{compiler} {language}: aligned stack probe failed at case {run.returncode}"
        )
    return {
        "compiler": compiler,
        "language": language,
        "direct": len(fixtures),
        "sret": len(fixtures),
    }


def compare_alignment(
    root: Path, compiler: str, frontend: str, *, hidden: bool
) -> dict[str, object]:
    family = "fixed_stack_overaligned_sret" if hidden else "fixed_stack_overaligned"
    root.mkdir()
    released, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    old = _fixed_stack_overaligned(family, False, False)
    for directory, probe in (
        (released, old),
        (replacement, _fixed_stack_overaligned(family, True, False)),
        (control, _fixed_stack_overaligned(family, False, True)),
    ):
        body = probe.body
        if directory == control:
            body = body.replace("int observed =", "volatile int observed =")
        _build(
            directory,
            Source(probe.header, '#include "api.h"\n' + body),
            compiler=compiler,
        )
    if (released / "libpilot.so").read_bytes() == (
        control / "libpilot.so"
    ).read_bytes():
        raise ValueError("aligned record control did not change provider bytes")
    (released / "client.c").write_text(old.client, encoding="utf-8")
    subprocess.run(
        [compiler, "-std=c17", "-O2", "client.c", "./libpilot.so", "-o", "client"],
        cwd=released,
        check=True,
        timeout=30,
    )
    executable = (released / "client").resolve()
    exits = [
        subprocess.run([executable], cwd=folder, timeout=10).returncode
        for folder in (released, replacement, control)
    ]
    if exits != [17, 29, 17]:
        raise ValueError(f"{family}: unexpected frozen client outcomes {exits}")
    l0 = _scan(released, replacement, frontend, PROFILES["L0"], False)
    changed = _scan(released, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(released, control, frontend, PROFILES["L2"], False)
    alignments = [
        (f.old_value, f.new_value)
        for f in changed.findings
        if f.kind == "TYPE_ALIGNMENT_CHANGED" and f.symbol == "Packet"
    ]
    if (l0.verdict, changed.verdict, neutral.verdict) != (
        "NO_CHANGE",
        "BREAKING",
        "NO_CHANGE",
    ) or (alignments != [("256", "512")] or l0.findings or neutral.findings):
        raise ValueError(f"{family}: unexpected evidence {l0}, {changed}, {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "alignment_findings": alignments,
    }
