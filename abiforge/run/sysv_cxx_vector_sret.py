# SPDX-License-Identifier: Apache-2.0
"""Verify the effect of a hidden C++ result pointer on later SysV arguments."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_vector_sret import (
    REPRESENTATIVES,
    TRANSITIONS,
    case_name,
    placement,
    representative,
)
from abiforge.model.sysv_cxx_wide_vector import MODES, OPTIONS, Mode
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import compile_frozen_client, observe_frozen_client
from abiforge.run.sysv_cxx_vector_prefix import _capture
from abiforge.run.sysv_cxx_wide_vector import host_supports_avx2

_HEADER = """\
using Vec = float __attribute__((vector_size(32)));
struct alignas(32) Wide { Vec lanes; };
struct Mixed { unsigned long code; double fraction; };
struct Result { unsigned long value; DESTRUCTOR };
static_assert(sizeof(Result) == 8 && alignof(Result) == 8);
static_assert(__builtin_offsetof(Result, value) == 0);
static_assert(sizeof(Mixed) == 16 && alignof(Mixed) == 8);
static_assert(sizeof(Wide) == 32 && alignof(Wide) == 32);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wreturn-type-c-linkage"
extern "C" Result measure(unsigned long, unsigned long, unsigned long, unsigned long, unsigned long,
                          double, double, double, double, double, double, double, Mixed, Wide);
#pragma clang diagnostic pop
extern "C" int status_code();
"""
_CLIENT = """\
#include "api.h"
#include <cstdio>
int main(int argc, char**) {
    std::printf("%d\\n", status_code());
    if (argc > 1) {
        Mixed mixed{100, 25};
        Wide wide{{1, 2, 3, 4, 5, 6, 7, 8}};
        Result result = measure(1, 2, 3, 4, 5, 1, 2, 3, 4, 5, 6, 7, mixed, wide);
        std::printf("%lu\\n", result.value);
    }
}
"""
_KEYS = (
    "kind",
    "symbol",
    "description",
    "old_value",
    "new_value",
    "compatibility_decision",
)


def _source(sret: bool, *, control: bool) -> Source:
    header = _HEADER.replace("DESTRUCTOR", "~Result() {}" if sret else "")
    qualifier = "volatile " if control else ""
    return Source(
        header,
        f"""#include "api.h"
extern "C" int status_code() {{ return 97; }}
extern "C" Result measure(unsigned long first, unsigned long, unsigned long, unsigned long,
                          unsigned long, double, double, double, double, double, double,
                          double, Mixed arg, Wide v) {{
    {qualifier}unsigned long result = first + arg.code + static_cast<unsigned long>(arg.fraction + v.lanes[6]);
    return Result{{result}};
}}
""",
        is_cxx=True,
    )


def _lowering(folder: Path, mode: Mode, sret: bool) -> dict[str, str]:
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
    signature = re.search(
        r"^(define [^\n]*@measure\((.*)\)) [^\n]*\{", ir, re.MULTILINE
    )
    body = re.search(r"^measure:.*?^\.Lfunc_end\d+:", asm, re.MULTILINE | re.DOTALL)
    if signature is None or body is None:
        raise ValueError(f"{folder}: missing Clang observation")
    arguments = signature[2].split(", ")
    result = "sret" if "sret(%struct.Result)" in arguments[0] else "rax"
    explicit = arguments[1:] if result == "sret" else arguments
    if (
        len(explicit) != (14 if sret else 15)
        or any(not slot.startswith("i64 ") for slot in explicit[:5])
        or any(not slot.startswith("double ") for slot in explicit[5:12])
    ):
        raise ValueError(f"{folder}: unexpected scalar prefix {signature[1]}")
    prefix = "stack" if "byval(%struct.Mixed) align 8 " in explicit[12] else "gpr+sse"
    wide = "ymm7" if explicit[-1].startswith("<8 x float> ") else "stack"
    if (
        (result, prefix, wide) != placement(mode, sret)
        or (sret and ("void @measure" not in signature[1] or "%rdi" not in body[0]))
        or (not sret and "i64 @measure" not in signature[1])
        or (
            prefix == "gpr+sse"
            and (
                not explicit[12].startswith("i64 ")
                or not explicit[13].startswith("double ")
            )
        )
        or (wide == "ymm7" and "%ymm7" not in body[0])
        or (wide == "stack" and "byval(%struct.Wide) align 32 " not in explicit[-1])
        or not re.search(r"\d+\(%r(?:bp|sp)\)", body[0])
    ):
        raise ValueError(
            f"{folder}: unexpected compiler transport {signature[1]}\n{body[0]}"
        )
    return {
        "result": result,
        "prefix": prefix,
        "wide": wide,
        "llvm": signature[1],
        "assembly": body[0],
    }


def _l2(
    old: Path,
    new: Path,
    output: Path,
    *,
    old_position: str,
    new_position: str,
    same_result: bool,
    old_sret: bool,
) -> dict[str, Any]:
    _cli("compare", old, new, "-o", f"json={output}", expected=0 if same_result else 4)
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report):
        raise ValueError(f"{output}: expected L2 evidence")
    findings = report["changes"]
    transport = [f for f in findings if f["kind"] == "calling_convention_changed"]
    expected = []
    if old_position != new_position:
        before, after = (
            "256-bit vector register" if position == "ymm7" else "stack"
            for position in (old_position, new_position)
        )
        expected.append(
            (
                "measure",
                before,
                after,
                f"Wide vector parameter 14 changed from {before} to {after}",
            )
        )
    elif not same_result:
        registers = "INTEGER/SSE registers"
        before, after = (
            (registers, "stack") if old_sret is False else ("stack", registers)
        )
        expected.append(
            (
                "measure",
                before,
                after,
                f"C++ aggregate parameter 13 changed from {before} to {after}",
            )
        )
    actual = [
        (f["symbol"], f["old_value"], f["new_value"], f["description"])
        for f in transport
    ]
    direct, indirect = "regs(INTEGER)", "memory (sret)"
    result_before, result_after = (indirect, direct) if old_sret else (direct, indirect)
    returns = [
        (f["symbol"], f["old_value"], f["new_value"])
        for f in findings
        if f["kind"] == "struct_return_convention_changed"
    ]
    if (
        actual != expected
        or returns != ([] if same_result else [("Result", result_before, result_after)])
        or (same_result and findings)
    ):
        raise ValueError(f"{output}: unexpected findings {findings}")
    return {
        "verdict": report["verdict"],
        "diagnostics": [{k: f.get(k) for k in _KEYS} for f in findings],
    }


def replay(root: Path, *, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    artifacts: dict[str, dict[str, Any]] = {}
    clients = {}
    execute = host_supports_avx2()
    for mode in MODES[:2] if compact else MODES:
        for sret in (False, True):
            old = root / f"old-{mode}-{int(sret)}"
            new = root / f"new-{mode}-{int(sret)}"
            baseline = _build(
                old,
                _source(sret, control=False),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            replacement = _build(
                new,
                _source(sret, control=True),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            if (
                baseline["elf_sha256"] == replacement["elf_sha256"]
                or baseline["header_sha256"] != replacement["header_sha256"]
            ):
                raise ValueError(
                    "expected revised binary and retained header in compatible control"
                )
            for path, artifact in ((old, baseline), (new, replacement)):
                _capture(path, mode)
                artifacts[path.name] = {**artifact, **_lowering(path, mode, sret)}
            client = compile_frozen_client(
                old, "frozen", _CLIENT, compiler="clang++", extra_flags=OPTIONS[mode]
            )
            clients[(mode, sret)] = (client, sha256(client.read_bytes()).hexdigest())
            if execute and observe_frozen_client(client, old, "measure") != (97, 133):
                raise ValueError(
                    f"{client}: unexpected result against the old provider"
                )

    rows: dict[str, Any] = {}
    for mode, old_sret, new_sret in REPRESENTATIVES if compact else TRANSITIONS:
        name = case_name(mode, old_sret, new_sret)
        old = root / f"old-{mode}-{int(old_sret)}"
        new = root / f"new-{mode}-{int(new_sret)}"
        same = old_sret == new_sret
        old_place, new_place = (artifacts[p.name]["wide"] for p in (old, new))
        observed = None
        if execute:
            client, _ = clients[(mode, old_sret)]
            observed = observe_frozen_client(
                client, new, *(("measure",) if same else ())
            )
            if observed != ((97, 133) if same else (97,)):
                raise ValueError(f"{name}: unexpected frozen result {observed}")
        rows[name] = {
            "representative": case_name(*representative(mode, old_sret, new_sret)),
            "result": tuple(artifacts[p.name]["result"] for p in (old, new)),
            "prefix": tuple(artifacts[p.name]["prefix"] for p in (old, new)),
            "vector": (old_place, new_place),
            "native": observed,
            "L2": _l2(
                old / "snapshot.json",
                new / "snapshot.json",
                root / f"{name}.json",
                old_position=old_place,
                new_position=new_place,
                same_result=same,
                old_sret=old_sret,
            ),
        }
    if any(row != rows[row["representative"]] for row in rows.values()):
        raise ValueError("a representative lost observed transport or diagnostics")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in clients.values()
    ):
        raise ValueError("a frozen client changed")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "native_executed": execute,
        "artifacts": artifacts,
        "frozen": {f"{m}-{int(v)}": digest for (m, v), (_, digest) in clients.items()},
        "representatives": {
            case_name(*p): case_name(*representative(*p)) for p in TRANSITIONS
        },
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.build, compact=args.compact)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
