# SPDX-License-Identifier: Apache-2.0
"""Replay shared virtual bases and vbase displacements on Linux SysV AMD64."""

from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path
from typing import Any

from abiforge.run.c_abi_l2 import _cli
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/sysv_cxx_virtual_subobjects.csv"
)
SLOTS = FIXTURE.with_name("sysv_cxx_virtual_subobject_slots.csv")
NESTED = FIXTURE.with_name("sysv_cxx_nested_virtual_subobjects.csv")
NESTED_SLOTS = FIXTURE.with_name("sysv_cxx_nested_virtual_slots.csv")

_NESTED_BASES = {3: (1, 0), 4: (0, 2), 5: (4, 3), 6: (3, 5), 7: (6, 2)}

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


def _preorder(ids: list[int] | tuple[int, ...]) -> list[int]:
    return [
        visit for id_ in ids for visit in (id_, *_preorder(_NESTED_BASES.get(id_, ())))
    ]


def _derived_class(
    name: str, parents: list[int], payload: int, destinations: list[int]
) -> str:
    bases = ", ".join(f"virtual V{id_}" for id_ in parents)
    captures = "\n".join(
        f"    construction[{j}] = offset(static_cast<V{id_}*>(this), this);"
        for j, id_ in enumerate(destinations)
    )
    return f"""\
struct {name} : {bases} {{
  unsigned char data[{payload}]{{}};
  static inline std::intptr_t construction[{len(destinations)}];
  {name}() {{
{captures}
  }}
}};"""


def _case(
    program: list[str], name: str, schedule: str, tail: int, *, nested: bool
) -> None:
    arms = []
    calls = []
    requests = []
    for i, descriptor in enumerate(schedule.split(";")):
        width, ids = descriptor.split(":")
        arm = f"{name}Arm{i}"
        arms.append(arm)
        parents = [int(id_) for id_ in ids.split("+")]
        destinations = list(dict.fromkeys(_preorder(parents))) if nested else parents
        requests.extend(destinations)
        program.append(_derived_class(arm, parents, int(width), destinations))
        arm_ptr = f"arm{i}"
        calls.extend(
            (
                f"  auto* {arm_ptr} = static_cast<{arm}*>(&object);",
                f"  print(offset({arm_ptr}, &object));",
                *(
                    f"  observe<V{id_}>({arm_ptr}, &object, {arm}::construction[{j}]);"
                    for j, id_ in enumerate(destinations)
                ),
            )
        )
    if nested:
        for owner in dict.fromkeys(requests):
            for j, target in enumerate(_NESTED_BASES.get(owner, ())):
                calls.append(
                    f"  observe<V{target}>(static_cast<V{owner}*>(&object), &object, "
                    f"V{owner}::construction[{j}]);"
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


def replay(root: Path, compiler: str, *, nested: bool = False) -> dict[str, int]:
    """Compare native absolute addresses and both conversion phases with Lean."""
    root.mkdir()
    fixture = NESTED if nested else FIXTURE
    with fixture.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    program = [_LEAVES, _OBSERVE]
    if nested:
        for id_, parents in _NESTED_BASES.items():
            program.append(_derived_class(f"V{id_}", list(parents), id_, list(parents)))
    names = [f"Profile{i}" for i in range(len(rows))]
    for name, (schedule, tail, _) in zip(names, rows, strict=True):
        _case(program, name, schedule, int(tail), nested=nested)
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


_NESTED_SLOT_PROBE = """\
#include "api.h"
#include <cstdint>
#include <cstdio>

static auto displacement(const void* ptr, const void* base) {
  return reinterpret_cast<std::intptr_t>(ptr) - reinterpret_cast<std::intptr_t>(base);
}
int main() {
  const T& object = entry();
  const P* inner = static_cast<const P*>(&object);
  const A* shared = static_cast<const A*>(static_cast<const Q*>(&object));
  const A* a = static_cast<const A*>(inner);
  const B* b = static_cast<const B*>(inner);
  std::printf("%zu %zu %ld %ld %d %d %d\\n", sizeof(T), alignof(T),
    displacement(a, inner), displacement(b, inner), a == shared, a->a, b->b);
}
"""


def _measure_slots(
    folder: Path, compiler: str, *, header: str, body: str, probe: str
) -> tuple[int, ...]:
    folder.mkdir()
    (folder / "api.h").write_text(header, encoding="utf-8")
    (folder / "provider.cpp").write_text('#include "api.h"\n' + body, encoding="utf-8")
    (folder / "probe.cpp").write_text(probe, encoding="utf-8")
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
        ["strip", "--strip-all", "-o", "libpilot.so", "debug.so"],
        cwd=folder,
        check=True,
        timeout=30,
    )
    subprocess.run(
        [compiler, "-std=c++20", "-O1", "probe.cpp", "./libpilot.so", "-o", "probe"],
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


def _slot_provider(folder: Path, compiler: str, case: str) -> tuple[int, ...]:
    bases = "virtual V1, virtual V0" if case == "new" else "virtual V0, virtual V1"
    width = 9 if case == "shifted" else 1
    header = (
        "struct alignas(8) V0 { unsigned char a[3]{}; };\n"
        "struct alignas(8) V1 { unsigned char a[5]{}; };\n"
        f"struct Direct : {bases} {{ unsigned char marker[{width}]{{}}; virtual int method() const; }};\n"
        "const Direct& get_direct();\n"
    )
    statement = "volatile int v = 7; return v;" if case == "control" else "return 7;"
    body = (
        f"int Direct::method() const {{ {statement} }}\n"
        "const Direct& get_direct() { static Direct instance; return instance; }\n"
    )
    return _measure_slots(folder, compiler, header=header, body=body, probe=_SLOT_PROBE)


def _slot_report(old: Path, new: Path, report: Path, expected: int) -> dict[str, Any]:
    _cli(
        "compare",
        old,
        new,
        "-o",
        f"json={report}",
        expected=expected,
        expected_report=report,
    )
    return json.loads(report.read_text(encoding="utf-8"))


def _slot_profiles(path: Path) -> dict[str, tuple[int, ...]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return {case: tuple(map(int, row)) for case, *row in csv.reader(stream)}


def compare_slots(root: Path, compiler: str) -> dict[str, Any]:
    """Compare stripped providers and independently inspect the old conversion slots."""
    root = root.resolve()
    root.mkdir()
    expected = _slot_profiles(SLOTS)
    observed = {case: _slot_provider(root / case, compiler, case) for case in expected}
    if observed != expected:
        raise ValueError(
            f"{compiler}: vbase displacement trace {observed}, expected {expected}"
        )
    if (root / "old/libpilot.so").read_bytes() == (
        root / "control/libpilot.so"
    ).read_bytes():
        raise ValueError("virtual base slot control did not change provider bytes")
    reports = {}
    for case, artifact, expected_exit in (
        ("new", "libpilot.so", 4),
        ("new", "debug.so", 4),
        ("control", "libpilot.so", 1),
        ("shifted", "libpilot.so", 1),
    ):
        report = root / f"{case}-{artifact}.json"
        reports[case, artifact] = _slot_report(
            root / "old" / artifact, root / case / artifact, report, expected_exit
        )
    return {"native": observed, "reports": reports}


def compare_nested_slots(root: Path, compiler: str) -> dict[str, Any]:
    """Measure the paired DWARF floor for an inner virtual base with no primary table."""
    root = root.resolve()
    root.mkdir()
    expected = _slot_profiles(NESTED_SLOTS)
    observed = {}
    for case in expected:
        order = "virtual B, virtual A" if case == "new" else "virtual A, virtual B"
        header = (
            "struct A { int a = 71; }; struct B { int b = 93; };\n"
            f"struct P : {order} {{ int p = 17; }};\n"
            "struct Q : virtual A { int q = 19; };\n"
            "struct T : virtual P, virtual Q { int t = 22; virtual int sum() const; };\n"
            "T& entry();\n"
        )
        value = "volatile int v = t; return v" if case == "control" else "return t"
        body = (
            f"int T::sum() const {{ {value} + p + q + a + b; }}\n"
            "T& entry() { static T object; return object; }\n"
        )
        observed[case] = _measure_slots(
            root / case, compiler, header=header, body=body, probe=_NESTED_SLOT_PROBE
        )
    if observed != expected:
        raise ValueError(
            f"{compiler}: nested slot trace {observed}, expected {expected}"
        )
    old, new, control = (root / case for case in ("old", "new", "control"))
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("nested virtual base control did not change provider bytes")
    reports = {
        "l0": _slot_report(
            old / "libpilot.so", new / "libpilot.so", root / "l0.json", 1
        ),
        "l1_old": _slot_report(
            old / "debug.so", new / "libpilot.so", root / "l1-old.json", 1
        ),
        "l1_new": _slot_report(
            old / "libpilot.so", new / "debug.so", root / "l1-new.json", 1
        ),
        "l1": _slot_report(old / "debug.so", new / "debug.so", root / "l1.json", 4),
        "l1_control": _slot_report(
            old / "debug.so", control / "debug.so", root / "l1-control.json", 0
        ),
        "l2": compare_stripped_cxx(old, new, root, headers=True, expected=4),
    }
    return {"native": observed, "reports": reports}
