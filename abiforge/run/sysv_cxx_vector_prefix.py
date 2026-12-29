# SPDX-License-Identifier: Apache-2.0
"""Verify layout-induced vector transport changes without switching target options."""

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
from abiforge.model.sysv_cxx_vector_prefix import (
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
from abiforge.run.sysv_cxx_wide_vector import host_supports_avx2

_HEADER = """\
using Vec = float __attribute__((vector_size(32)));
struct alignas(32) Wide { Vec lanes; };
struct alignas(16) Prefix { double fraction; EXTRA };
static_assert(sizeof(Prefix) == 16 && alignof(Prefix) == 16);
static_assert(__builtin_offsetof(Prefix, fraction) == 0);
static_assert(sizeof(Wide) == 32 && alignof(Wide) == 32);
extern "C" int measure(unsigned long, unsigned long, unsigned long,
                        unsigned long, unsigned long, unsigned long,
                        double, double, double, double, double, double, double,
                        Prefix, Wide);
extern "C" int status_code();
"""
_CLIENT = """\
#include "api.h"
#include <cstdio>
int main(int argc, char**) {
    std::printf("%d\\n", status_code());
    if (argc > 1) {
        Prefix prefix{25.0};
        Wide wide{{1, 2, 3, 4, 5, 6, 7, 8}};
        std::printf("%d\\n", measure(1, 2, 3, 4, 5, 6, 1, 2, 3, 4, 5, 6, 7, prefix, wide));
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


def _source(mixed: bool, *, control: bool, destructor: bool) -> Source:
    member = "~Prefix() {}" if destructor else "unsigned long tag;"
    header = _HEADER.replace("EXTRA", member if mixed else "")
    qualifier = "volatile " if control else ""
    return Source(
        header,
        f"""#include "api.h"
extern "C" int status_code() {{ return 97; }}
extern "C" int measure(unsigned long, unsigned long, unsigned long,
                        unsigned long, unsigned long, unsigned long,
                        double, double, double, double, double, double, double,
                        Prefix p, Wide v) {{
    {qualifier}int result = int(p.fraction + v.lanes[6]);
    return result;
}}
""",
        is_cxx=True,
    )


def _capture(folder: Path, mode: Mode) -> Path:
    return capture_with_options(folder, OPTIONS[mode])


def capture_with_options(folder: Path, options: tuple[str, ...]) -> Path:
    snapshot = folder / "snapshot.json"
    _cli(
        "dump",
        folder / "libpilot.so",
        "--header",
        folder / "api.h",
        "--set",
        "compile.lang=c++",
        "--set",
        "compile.frontend=clang",
        "--set",
        f"compile.options={json.dumps(options)}",
        "-o",
        snapshot,
    )
    return snapshot


def _lowering(
    folder: Path, mode: Mode, mixed: bool, *, destructor: bool
) -> dict[str, str]:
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
        raise ValueError(f"{folder}: missing compiler observation for measure")
    arguments = signature[2].split(", ")
    if (
        len(arguments) != 15
        or any(not slot.startswith("i64 ") for slot in arguments[:6])
        or any(not slot.startswith("double ") for slot in arguments[6:13])
    ):
        raise ValueError(f"{folder}: unexpected scalar prefix {signature[1]}")
    prefix_arg = arguments[13]
    if prefix_arg.startswith("ptr ") and "byval(" not in prefix_arg:
        prefix = "indirect-stack"
    elif "byval(%struct.Prefix) align 16 " in prefix_arg:
        prefix = "stack"
    else:
        prefix = "xmm7"
    wide = "ymm7" if arguments[14].startswith("<8 x float> ") else "stack"
    if (
        (prefix, wide) != placement(mode, mixed, destructor=destructor)
        or (
            prefix == "xmm7"
            and (not arguments[13].startswith("double ") or "%xmm7" not in body[0])
        )
        or (
            prefix == "indirect-stack"
            and re.search(r"movq\s+\d+\(%r(?:bp|sp)\), %r\w+", body[0]) is None
        )
        or (wide == "ymm7" and "%ymm7" not in body[0])
        or (wide == "stack" and "byval(%struct.Wide) align 32 " not in arguments[14])
        or not re.search(r"\d+\(%r(?:bp|sp)\)", body[0])
    ):
        raise ValueError(
            f"{folder}: compiler disagrees with placement {signature[1]}\n{body[0]}"
        )
    return {"prefix": prefix, "wide": wide, "llvm": signature[1], "assembly": body[0]}


def _l2(
    old: Path,
    new: Path,
    output: Path,
    *,
    old_position: str,
    new_position: str,
    old_prefix: str,
    new_prefix: str,
    same_prefix: bool,
    destructor: bool,
) -> dict[str, Any]:
    _cli("compare", old, new, "-o", f"json={output}", expected=0 if same_prefix else 4)
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report):
        raise ValueError(f"{output}: expected option-aware L2 evidence")
    diagnostics = report["changes"]
    transport = [f for f in diagnostics if f["kind"] == "calling_convention_changed"]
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
                f"Wide vector parameter 15 changed from {before} to {after}",
            )
        )
    elif not same_prefix and not destructor:
        before, after = (
            "stack" if prefix == "stack" else "SSE register"
            for prefix in (old_prefix, new_prefix)
        )
        expected.append(
            (
                "measure",
                before,
                after,
                f"C++ aggregate parameter 14 changed from {before} to {after}",
            )
        )
    actual = [
        (f["symbol"], f["old_value"], f["new_value"], f["description"])
        for f in transport
    ]
    if actual != expected or (same_prefix and diagnostics):
        raise ValueError(f"{output}: unexpected findings {diagnostics}")
    if destructor and not same_prefix:
        direction = (
            "p13:nontrivial" if old_prefix == "indirect-stack" else "p13:trivial",
            "p13:nontrivial" if new_prefix == "indirect-stack" else "p13:trivial",
        )
        traits = [
            (f["symbol"], f["old_value"], f["new_value"])
            for f in diagnostics
            if f["kind"] == "value_abi_trait_changed"
        ]
        if traits != [("measure", *direction)]:
            raise ValueError(
                f"{output}: missing independent call-triviality diagnostic {traits}"
            )
    return {
        "verdict": report["verdict"],
        "diagnostics": [{k: f.get(k) for k in _KEYS} for f in diagnostics],
    }


def replay(
    root: Path, *, compact: bool = False, destructor: bool = False
) -> dict[str, Any]:
    root.mkdir()
    root = root.resolve()
    compiled = {}
    clients = {}
    native = host_supports_avx2()
    for mode in MODES[:2] if compact else MODES:
        for mixed in (False, True):
            source = _source(mixed, control=False, destructor=destructor)
            before, after = (
                root / f"{side}-{mode}-{int(mixed)}" for side in ("old", "new")
            )
            baseline_elf = _build(
                before, source, compiler="clang++", extra_flags=OPTIONS[mode]
            )
            replacement_elf = _build(
                after,
                _source(mixed, control=True, destructor=destructor),
                compiler="clang++",
                extra_flags=OPTIONS[mode],
            )
            if (
                baseline_elf["elf_sha256"] == replacement_elf["elf_sha256"]
                or baseline_elf["header_sha256"] != replacement_elf["header_sha256"]
            ):
                raise ValueError(
                    "expected revised code and a retained header in the compatible control"
                )
            for folder, artifact in ((before, baseline_elf), (after, replacement_elf)):
                _capture(folder, mode)
                compiled[folder.name] = {
                    **artifact,
                    **_lowering(folder, mode, mixed, destructor=destructor),
                }
            client = compile_frozen_client(
                before, "frozen", _CLIENT, compiler="clang++", extra_flags=OPTIONS[mode]
            )
            clients[(mode, mixed)] = (client, sha256(client.read_bytes()).hexdigest())
            if native and observe_frozen_client(client, before, "measure") != (97, 32):
                raise ValueError("old client disagrees with its original provider")
    rows: dict[str, Any] = {}
    for mode, old_mixed, new_mixed in REPRESENTATIVES if compact else TRANSITIONS:
        name = case_name(mode, old_mixed, new_mixed, destructor=destructor)
        old, new = (
            root / f"old-{mode}-{int(old_mixed)}",
            root / f"new-{mode}-{int(new_mixed)}",
        )
        old_place, new_place = (compiled[p.name]["wide"] for p in (old, new))
        same = old_mixed == new_mixed
        client, _ = clients[(mode, old_mixed)]
        observations = None
        if native:
            observations = observe_frozen_client(
                client, new, *(("measure",) if same else ())
            )
            if observations != ((97, 32) if same else (97,)):
                raise ValueError(
                    f"{name}: unexpected native observations {observations}"
                )
        rows[name] = {
            "representative": case_name(
                *representative(mode, old_mixed, new_mixed), destructor=destructor
            ),
            "prefix": tuple(compiled[p.name]["prefix"] for p in (old, new)),
            "vector": (old_place, new_place),
            "native": observations,
            "L2": _l2(
                old / "snapshot.json",
                new / "snapshot.json",
                root / f"{name}.json",
                old_position=old_place,
                new_position=new_place,
                old_prefix=compiled[old.name]["prefix"],
                new_prefix=compiled[new.name]["prefix"],
                same_prefix=same,
                destructor=destructor,
            ),
        }
    if any(row != rows[row["representative"]] for row in rows.values()):
        raise ValueError("a representative lost emitted diagnostics or observations")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in clients.values()
    ):
        raise ValueError("a frozen client changed")
    return {
        "glibc": native_glibc_version(),
        "prefix_variant": "destructor" if destructor else "field",
        "native_executed": native,
        "artifacts": compiled,
        "frozen": {
            f"{mode}-{int(mixed)}": digest
            for (mode, mixed), (_, digest) in clients.items()
        },
        "representatives": {
            case_name(*p, destructor=destructor): case_name(
                *representative(*p), destructor=destructor
            )
            for p in TRANSITIONS
        },
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--destructor", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.build, compact=args.compact, destructor=args.destructor)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
