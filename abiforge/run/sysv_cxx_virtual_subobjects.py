# SPDX-License-Identifier: Apache-2.0
"""Replay shared virtual bases and vbase displacements on Linux SysV AMD64."""

from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path
from typing import Any

from abiforge.run.c_abi_l2 import _cli

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/sysv_cxx_virtual_subobjects.csv"
)
SLOTS = FIXTURE.with_name("sysv_cxx_virtual_subobject_slots.csv")

_LEAVES = """\
struct alignas(16) V0 { unsigned char data[3]{}; constexpr V0() {} };
struct alignas(8) V1 { unsigned char data[5]{}; constexpr V1() {} };
struct alignas(4) V2 { unsigned char data[2]{}; constexpr V2() {} };
"""

_OBSERVE = """\
#include <cstdint>
#include <cstdio>

static auto offset(const void* ptr, const void* base) {
    return reinterpret_cast<std::intptr_t>(ptr) - reinterpret_cast<std::intptr_t>(base);
}

static void print(std::intptr_t value) {
    std::printf("%lld ", static_cast<long long>(value));
}

template<class V, class Arm, class Object>
static void observe(Arm* arm, Object* object, std::intptr_t constructed) {
    const V* root = static_cast<const V*>(arm);
    print(offset(root, object));
    print(offset(root, arm));
    print(constructed);
}
"""


def _case(program: list[str], name: str, schedule: str, tail: int) -> None:
    arms = []
    calls = []
    for i, descriptor in enumerate(schedule.split(";")):
        width, ids = descriptor.split(":")
        arm = f"{name}Arm{i}"
        arms.append(arm)
        leaves = [f"V{int(id_)}" for id_ in ids.split("+")]
        bases = ", ".join(f"virtual {leaf}" for leaf in leaves)
        program.extend(
            (
                f"struct {arm} : {bases} {{",
                f"  unsigned char data[{int(width)}]{{}};",
                f"  static inline std::intptr_t construction[{len(leaves)}];",
                f"  {arm}() {{",
                *(
                    f"    construction[{j}] = offset(static_cast<{leaf}*>(this), this);"
                    for j, leaf in enumerate(leaves)
                ),
                "  }",
                "};",
            )
        )
        arm_ptr = f"arm{i}"
        calls.extend(
            (
                f"  auto* {arm_ptr} = static_cast<{arm}*>(&object);",
                f"  print(offset({arm_ptr}, &object));",
                *(
                    f"  observe<{leaf}>({arm_ptr}, &object, {arm}::construction[{j}]);"
                    for j, leaf in enumerate(leaves)
                ),
            )
        )
    core = f"{name}Core"
    program.append(
        f"struct {core} : {', '.join(arms)} {{ unsigned char marker{{}}; }};"
    )
    complete = core
    if tail > 1:
        complete = f"{name}Outer"
        program.append(
            f"struct {complete} : {core} {{ unsigned char extension[{tail - 1}]{{}}; }};"
        )
    program.extend(
        (
            f"static void run{name}() {{",
            f"  {complete} object;",
            f"  print(sizeof({complete})); print(alignof({complete}));",
            *calls,
            '  std::puts("");',
            "}",
        )
    )


def replay(root: Path, compiler: str) -> dict[str, int]:
    """Compare native absolute addresses and both conversion phases with Lean."""
    root.mkdir()
    with FIXTURE.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    program = [_LEAVES, _OBSERVE]
    names = [f"Profile{i}" for i in range(len(rows))]
    for name, (schedule, tail, _) in zip(names, rows, strict=True):
        _case(program, name, schedule, int(tail))
    program.extend(("int main() {", *(f"  run{name}();" for name in names), "}"))
    source = root / "virtual.cpp"
    executable = root / "virtual"
    source.write_text("\n".join(program), encoding="utf-8")
    subprocess.run(
        [compiler, "-std=c++20", "-O1", source, "-o", executable],
        check=True,
        timeout=150,
    )
    trace = subprocess.check_output([executable.resolve()], text=True, timeout=20)
    observations = 0
    for (schedule, tail, expected), line in zip(rows, trace.splitlines(), strict=True):
        actual = line.split()
        if actual != expected.split(":"):
            raise ValueError(
                f"{compiler}, {schedule}, tail {tail}: {actual!r}, expected {expected}"
            )
        observations += len(actual)
    return {"profiles": len(rows), "observations": observations}


_SLOT_PROBE = r"""
#include "api.h"
#include <cstdio>
#include <cstdint>
#include <cstring>

static auto offset(const void* ptr, const void* base) {
  return reinterpret_cast<std::intptr_t>(ptr) - reinterpret_cast<std::intptr_t>(base);
}
static std::intptr_t word(const Direct& object, unsigned distance) {
  std::uintptr_t address_point;
  std::memcpy(&address_point, &object, sizeof address_point);
  std::intptr_t value;
  std::memcpy(&value, reinterpret_cast<const void*>(address_point - distance), sizeof value);
  return value;
}
int main() {
  const Direct& object = get_direct();
  std::printf("%zu %zu %ld %ld %ld %ld\n", sizeof(Direct), alignof(Direct),
    offset(static_cast<const V0*>(&object), &object), offset(static_cast<const V1*>(&object), &object),
    word(object, 24), word(object, 32));
}
"""


def _slot_provider(folder: Path, compiler: str, case: str) -> tuple[int, ...]:
    folder.mkdir()
    bases = "virtual V1, virtual V0" if case == "new" else "virtual V0, virtual V1"
    width = 9 if case == "shifted" else 1
    (folder / "api.h").write_text(
        "struct alignas(8) V0 { unsigned char a[3]{}; };\n"
        "struct alignas(8) V1 { unsigned char a[5]{}; };\n"
        f"struct Direct : {bases} {{ unsigned char marker[{width}]{{}}; virtual int method() const; }};\n"
        "const Direct& get_direct();\n",
        encoding="utf-8",
    )
    body = "volatile int v = 7; return v;" if case == "control" else "return 7;"
    (folder / "provider.cpp").write_text(
        '#include "api.h"\n'
        f"int Direct::method() const {{ {body} }}\n"
        "const Direct& get_direct() { static Direct instance; return instance; }\n",
        encoding="utf-8",
    )
    (folder / "probe.cpp").write_text(_SLOT_PROBE, encoding="utf-8")
    subprocess.run(
        [
            compiler,
            "-std=c++20",
            "-O2",
            "-g",
            "-shared",
            "-fPIC",
            "provider.cpp",
            "-o",
            "debug.so",
        ],
        cwd=folder,
        check=True,
        timeout=30,
    )
    subprocess.run(
        ["strip", "--strip-all", "-o", "elf.so", "debug.so"],
        cwd=folder,
        check=True,
        timeout=30,
    )
    subprocess.run(
        [compiler, "-std=c++20", "-O1", "probe.cpp", "./elf.so", "-o", "probe"],
        cwd=folder,
        check=True,
        timeout=30,
    )
    return tuple(
        map(
            int,
            subprocess.check_output(
                ["./probe"], cwd=folder, text=True, timeout=10
            ).split(),
        )
    )


def compare_slots(root: Path, compiler: str) -> dict[str, Any]:
    """Compare stripped providers and independently inspect the old conversion slots."""
    root = root.resolve()
    root.mkdir()
    with SLOTS.open(encoding="utf-8", newline="") as stream:
        expected = {case: tuple(map(int, row)) for case, *row in csv.reader(stream)}
    observed = {case: _slot_provider(root / case, compiler, case) for case in expected}
    if observed != expected:
        raise ValueError(
            f"{compiler}: vbase displacement trace {observed}, expected {expected}"
        )
    if (root / "old/elf.so").read_bytes() == (root / "control/elf.so").read_bytes():
        raise ValueError("virtual base slot control did not change provider bytes")
    reports = {}
    for case, artifact, expected_exit in (
        ("new", "elf.so", 4),
        ("new", "debug.so", 4),
        ("control", "elf.so", 1),
        ("shifted", "elf.so", 1),
    ):
        report = root / f"{case}-{artifact}.json"
        _cli(
            "compare",
            root / "old" / artifact,
            root / case / artifact,
            "-o",
            f"json={report}",
            expected=expected_exit,
            expected_report=report,
        )
        reports[case, artifact] = json.loads(report.read_text(encoding="utf-8"))
    return {"native": observed, "reports": reports}
