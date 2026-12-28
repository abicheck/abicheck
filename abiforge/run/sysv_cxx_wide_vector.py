# SPDX-License-Identifier: Apache-2.0
"""Check C++ vector argument and result lowering against L2 and frozen clients."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abicheck.model.call_interface import CLANG_VECTOR_RETURN_WIDTH_PREFIX
from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_wide_vector import (
    MODES,
    OPTIONS,
    REPRESENTATIVES,
    TRANSITIONS,
    Mode,
    broken,
    case_name,
    representative,
)
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
typedef float Wide __attribute__((vector_size(32)));
struct alignas(32) Direct { Wide lanes; };
struct Mixed { unsigned long code; double fraction; };
static_assert(sizeof(Mixed) == 16 && alignof(Mixed) == 8);
struct alignas(32) Indirect { Wide lanes; ~Indirect() {} };
static_assert(sizeof(Direct) == 32 && sizeof(Indirect) == 32);
static_assert(alignof(Direct) == 32 && alignof(Indirect) == 32);
extern "C" int take_direct(Direct value);
extern "C" int take_last(double, double, double, double, double, double, double, Direct);
extern "C" int take_exhausted(double, double, double, double, double, double, double, double, Direct);
extern "C" int take_mixed_stack(unsigned long, unsigned long, unsigned long, unsigned long, unsigned long,
                                double, double, double, double, double, double, double, Mixed, Direct);
extern "C" int take_mixed_rollback(unsigned long, unsigned long, unsigned long, unsigned long,
                                   unsigned long, unsigned long, double, double, double, double,
                                   double, double, double, Mixed, Direct);
extern "C" int take_indirect(Indirect value);
namespace local_isa { extern "C" __attribute__((target("no-avx"))) int take_local_target(Direct value); }
extern "C" Direct give_direct();

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wreturn-type-c-linkage"
extern "C" Indirect give_indirect();
extern "C" const Direct& borrow_direct();
#pragma clang diagnostic pop
namespace local_isa { extern "C" __attribute__((target("no-avx"))) Direct give_local_target(); }
"""
_CLIENT = r"""
#include "api.h"
#include <cstdio>

int main(int argc, char**) {
    Indirect pointer{{1, 2, 3, 4, 5, 6, 7, 8}};
    Indirect returned = give_indirect();
    const int returned_indirect = int(returned.lanes[0] + returned.lanes[7] * 10);
    Direct direct{{1, 2, 3, 4, 5, 6, 7, 8}};
    const int exhausted = take_exhausted(1, 2, 3, 4, 5, 6, 7, 8, direct);
    Mixed mixed{100, 25};
    const int mixed_stack = take_mixed_stack(1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6, 7, mixed, direct);
    if (argc > 1) {
        Direct returned_direct = give_direct();
        std::printf("%d %d %d %d %d %d %d %d\n", take_indirect(pointer), returned_indirect,
                    exhausted, mixed_stack, take_direct(direct),
                    int(returned_direct.lanes[0] + returned_direct.lanes[7] * 5),
                    take_last(1, 2, 3, 4, 5, 6, 7, direct),
                    take_mixed_rollback(1, 2, 3, 4, 5, 6, 1, 2, 3, 4, 5, 6, 7, mixed, direct));
    } else {
        std::printf("%d %d %d %d\n", take_indirect(pointer), returned_indirect, exhausted, mixed_stack);
    }
}
"""
_RESULTS = (81, 73, 16, 132, 45, 37, 15, 133)
_DIAGNOSTIC_KEYS = (
    "kind",
    "symbol",
    "description",
    "old_value",
    "new_value",
    "compatibility_decision",
)


def _source(control: bool) -> Source:
    modifier = "volatile " if control else ""
    return Source(
        _HEADER,
        f"""#include "api.h"
extern "C" int take_direct(Direct value) {{
    {modifier}int result = int(value.lanes[0] + value.lanes[7] * 5);
    return result + 4;
}}
extern "C" int take_last(double first, double, double, double, double, double,
                         double last, Direct value) {{
    return int(first + last + value.lanes[6]);
}}
extern "C" int take_exhausted(double first, double, double, double, double, double,
                              double, double last, Direct value) {{
    return int(first + last + value.lanes[6]);
}}
extern "C" int take_mixed_stack(unsigned long, unsigned long, unsigned long, unsigned long, unsigned long,
                                double, double, double, double, double, double, double, Mixed mixed, Direct value) {{
    return int(mixed.code + mixed.fraction + value.lanes[6]);
}}
extern "C" int take_mixed_rollback(unsigned long, unsigned long, unsigned long, unsigned long,
                                   unsigned long, unsigned long, double, double, double, double,
                                   double, double, double, Mixed mixed, Direct value) {{
    return int(mixed.code + mixed.fraction + value.lanes[6]) + 1;
}}
extern "C" int take_indirect(Indirect value) {{
    {modifier}int result = int(value.lanes[0] + value.lanes[7] * 10);
    return result;
}}
namespace local_isa {{
extern "C" int take_local_target(Direct value) {{
    return int(value.lanes[6]);
}}
}}
extern "C" Direct give_direct() {{
    return Direct{{{{2, 4, 6, 8, 10, 12, 14, 7}}}};
}}
extern "C" const Direct& borrow_direct() {{
    static const Direct value{{{{2, 4, 6, 8, 10, 12, 14, 7}}}};
    return value;
}}
extern "C" Indirect give_indirect() {{
    return Indirect{{{{3, 4, 6, 8, 10, 12, 14, 7}}}};
}}
namespace local_isa {{
extern "C" Direct give_local_target() {{
    return Direct{{{{2, 4, 6, 8, 10, 12, 14, 7}}}};
}}
}}
""",
        is_cxx=True,
    )


def _lowering(folder: Path, mode: Mode) -> dict[str, str]:
    command = ["clang++", "-std=c++17", *OPTIONS[mode], "-O2", "-S"]
    ir = subprocess.check_output(
        [*command, "-emit-llvm", "pilot.cpp", "-o", "-"],
        cwd=folder,
        text=True,
        timeout=30,
    )
    asm = subprocess.check_output(
        [*command, "pilot.cpp", "-o", "-"], cwd=folder, text=True, timeout=30
    )
    signatures = {}
    for name in (
        "take_direct",
        "take_last",
        "take_exhausted",
        "take_mixed_stack",
        "take_mixed_rollback",
        "take_indirect",
        "give_direct",
        "give_indirect",
        "borrow_direct",
    ):
        match = re.search(
            rf"^(define [^\n]*@{name}\((.*)\)) [^\n]*\{{", ir, re.MULTILINE
        )
        if match is None:
            raise ValueError(f"{folder}: missing compiler signature for {name}")
        signatures[name] = match[1]
    direct = signatures["take_direct"].split("@take_direct(", 1)[1]
    indirect = signatures["take_indirect"].split("@take_indirect(", 1)[1]
    direct_result = signatures["give_direct"]
    indirect_result = signatures["give_indirect"]
    if (
        ("byval" in direct and direct.startswith("ptr ")) != (mode == "base")
        or direct.startswith("<8 x float> ") != (mode != "base")
        or not indirect.startswith("ptr ")
        or "byval" in indirect
        or ("void @give_direct(" in direct_result and "sret(" in direct_result)
        != (mode == "base")
        or ("<8 x float> @give_direct()" in direct_result) != (mode != "base")
        or "void @give_indirect(" not in indirect_result
        or "sret(" not in indirect_result
        or re.search(r"\bptr [^@]*@borrow_direct\(", signatures["borrow_direct"])
        is None
        or "sret(" in signatures["borrow_direct"]
    ):
        raise ValueError(
            f"{folder}: unexpected independent compiler lowering {signatures}"
        )
    for name, integer_count, sse_count, mixed in (
        ("take_last", 0, 7, False),
        ("take_exhausted", 0, 8, False),
        ("take_mixed_stack", 5, 7, True),
        ("take_mixed_rollback", 6, 7, True),
    ):
        types = signatures[name].split(f"@{name}(", 1)[1].rsplit(")", 1)[0].split(", ")
        prefix = ["i64 "] * integer_count + ["double "] * sse_count
        rollback = mixed and integer_count == 6
        if mixed and not rollback:
            prefix += ["i64 ", "double "]
        if rollback:
            prefix.append("ptr ")
        in_register = mode != "base" and (name == "take_last" or rollback)
        if (
            len(types) != len(prefix) + 1
            or any(not slot.startswith(kind) for slot, kind in zip(types, prefix))
            or (rollback and "byval(%struct.Mixed) align 8 " not in types[-2])
            or types[-1].startswith("<8 x float> ") != in_register
            or ("byval(" in types[-1] and types[-1].startswith("ptr "))
            != (not in_register)
            or (not in_register and "align 32 " not in types[-1])
        ):
            raise ValueError(
                f"{folder}: unexpected register pressure signature {signatures[name]}"
            )
        if mixed:
            signatures[f"{name}_mixed_location"] = "stack" if rollback else "gpr+sse"
        body = re.search(rf"^{name}:.*?^\.Lfunc_end\d+:", asm, re.MULTILINE | re.DOTALL)
        if body is None:
            raise ValueError(f"{folder}: no machine listing for {name}")
        if in_register and not re.search(r"%ymm7\b", body[0]):
            raise ValueError(f"{folder}: no YMM7 argument for {name}")
        if not in_register and not re.search(r"\d+\(%r(?:bp|sp)\)", body[0]):
            raise ValueError(f"{folder}: no stack access for {name}")
        signatures[f"{name}_location"] = "ymm7" if in_register else "stack"
    return signatures


def _capture(folder: Path, mode: Mode) -> Path:
    snapshot = folder / "snapshot.json"
    _cli(
        "dump",
        folder / "libpilot.so",
        "--header",
        str(folder / "api.h"),
        "--set",
        "compile.lang=c++",
        "--set",
        "compile.frontend=clang",
        "--set",
        f"compile.options={json.dumps(OPTIONS[mode])}",
        "-o",
        snapshot,
    )
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    metadata = data["sections"]["provenance"]["payload"]["dump_provenance"][
        "ast_toolchain"
    ]
    for name in ("take_local_target", "give_local_target"):
        if metadata.get(CLANG_VECTOR_RETURN_WIDTH_PREFIX + name) != "unknown":
            raise ValueError(f"{snapshot}: local ISA override was lost for {name}")
    return snapshot


def _l2(
    old: Path, new: Path, output: Path, old_register: bool, new_register: bool
) -> dict[str, Any]:
    changed = old_register != new_register
    _cli("compare", old, new, "-o", f"json={output}", expected=4 if changed else 0)
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report):
        raise ValueError(f"{output}: no L2 evidence")
    expected = {}
    if changed:
        arg = "256-bit vector register"
        result = "256-bit vector registers"
        sret = "hidden result pointer"
        arg_before, arg_after = (arg, "stack") if old_register else ("stack", arg)
        ret_before, ret_after = (result, sret) if old_register else (sret, result)
        expected = {
            "take_direct": (
                arg_before,
                arg_after,
                f"Wide vector parameter 1 changed from {arg_before} to {arg_after}",
            ),
            "take_last": (
                arg_before,
                arg_after,
                f"Wide vector parameter 8 changed from {arg_before} to {arg_after}",
            ),
            "take_mixed_rollback": (
                arg_before,
                arg_after,
                f"Wide vector parameter 15 changed from {arg_before} to {arg_after}",
            ),
            "give_direct": (
                ret_before,
                ret_after,
                f"Wide vector aggregate return changed from {ret_before} to {ret_after}",
            ),
        }
    findings = report["changes"]
    if (
        len(findings) != len(expected)
        or {f["symbol"] for f in findings} != set(expected)
        or any(
            f["kind"] != "calling_convention_changed"
            or (f.get("old_value"), f.get("new_value"), f["description"])
            != expected[f["symbol"]]
            for f in findings
        )
    ):
        raise ValueError(f"{output}: unexpected diagnostics {findings}")
    return {
        "verdict": report["verdict"],
        "diagnostics": [{k: f.get(k) for k in _DIAGNOSTIC_KEYS} for f in findings],
    }


def replay(root: Path, *, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    modes = MODES[:2] if compact else MODES
    run_native = host_supports_avx2()
    artifacts: dict[str, dict[str, Any]] = {}
    clients = {}
    snapshots = {}
    for mode in modes:
        old, new = root / f"old-{mode}", root / f"new-{mode}"
        release = _build(
            old, _source(False), compiler="clang++", extra_flags=OPTIONS[mode]
        )
        control = _build(
            new, _source(True), compiler="clang++", extra_flags=OPTIONS[mode]
        )
        if (
            release["elf_sha256"] == control["elf_sha256"]
            or release["header_sha256"] != control["header_sha256"]
        ):
            raise ValueError(f"{mode}: expected revised code and unchanged header")
        for folder, artifact in ((old, release), (new, control)):
            artifacts[folder.name] = {**artifact, "lowering": _lowering(folder, mode)}
            snapshots[folder.name] = _capture(folder, mode)
        client = compile_frozen_client(
            old, "frozen", _CLIENT, compiler="clang++", extra_flags=OPTIONS[mode]
        )
        clients[mode] = (client, sha256(client.read_bytes()).hexdigest())
        if run_native and observe_frozen_client(client, old, "both") != _RESULTS:
            raise ValueError(f"{client}: released provider disagrees with the client")
    rows: dict[str, dict[str, Any]] = {}
    for old_mode, new_mode in REPRESENTATIVES if compact else TRANSITIONS:
        name = case_name(old_mode, new_mode)
        old, new = root / f"old-{old_mode}", root / f"new-{new_mode}"
        work = root / name
        work.mkdir()
        client, _ = clients[old_mode]
        changed = broken(old_mode, new_mode)
        native = None
        if run_native:
            native = observe_frozen_client(
                client, new, *(("both",) if not changed else ())
            )
            if native != (_RESULTS[:4] if changed else _RESULTS):
                raise ValueError(f"{name}: unexpected native result {native}")
        plain = compare_stripped_cxx(old, new, work, headers=True, expected=0)
        if plain["changes"] or plain["verdict"] != "NO_CHANGE":
            raise ValueError(f"{name}: unexpected L2 without explicit build options")
        old_register = (
            artifacts[old.name]["lowering"]["take_direct"]
            .split("@take_direct(", 1)[1]
            .startswith("<8 x float> ")
        )
        new_register = (
            artifacts[new.name]["lowering"]["take_direct"]
            .split("@take_direct(", 1)[1]
            .startswith("<8 x float> ")
        )
        actual = _l2(
            snapshots[old.name],
            snapshots[new.name],
            work / "option-aware.json",
            old_register,
            new_register,
        )
        rows[name] = {
            "representative": case_name(*representative(old_mode, new_mode)),
            "direct_registers": (old_register, new_register),
            "result_registers": tuple(
                "<8 x float> @give_direct()"
                in artifacts[p.name]["lowering"]["give_direct"]
                for p in (old, new)
            ),
            "last_argument_locations": tuple(
                artifacts[p.name]["lowering"]["take_last_location"] for p in (old, new)
            ),
            "exhausted_argument_locations": tuple(
                artifacts[p.name]["lowering"]["take_exhausted_location"]
                for p in (old, new)
            ),
            "mixed_fit_locations": tuple(
                (
                    artifacts[p.name]["lowering"]["take_mixed_stack_mixed_location"],
                    artifacts[p.name]["lowering"]["take_mixed_stack_location"],
                )
                for p in (old, new)
            ),
            "mixed_rollback_locations": tuple(
                (
                    artifacts[p.name]["lowering"]["take_mixed_rollback_mixed_location"],
                    artifacts[p.name]["lowering"]["take_mixed_rollback_location"],
                )
                for p in (old, new)
            ),
            "L2_default": plain["verdict"],
            "L2_with_options": actual,
            "native": native,
            "compatible": not changed,
        }
    for row in rows.values():
        if rows[row["representative"]] != row:
            raise ValueError(
                f"{row['representative']}: representative lost runtime or diagnostic evidence"
            )
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("a frozen vector client changed")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "native_executed": run_native,
        "artifacts": artifacts,
        "frozen": {mode: digest for mode, (_, digest) in clients.items()},
        "representatives": {
            case_name(*pair): case_name(*representative(*pair)) for pair in TRANSITIONS
        },
        "rows": rows,
    }


def host_supports_avx2() -> bool:
    """Execution uses v8f32 clients compiled at the selected x86 ISA level."""
    if not native_glibc_version():
        return False
    return any(
        "avx2" in line.split()
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines()
        if line.startswith("flags")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
