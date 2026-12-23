# SPDX-License-Identifier: Apache-2.0
"""Compare the same C artifacts at different depths against frozen clients."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.calibration import Source
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.c_abi_l2_probe import frozen_register_client
from abiforge.run.l2_mechanisms import _pack, _receipt
from abiforge.run.linux_calibration import _build


def packing(root: Path, backend: str, pack: int) -> dict[str, Any]:
    """Replay the hidden-flag probe with the actual switch on each side."""
    row = _pack(root, backend, "pointer", pack)
    folder = root / f"pack-pointer-{pack}"
    operands = []
    for side in ("old", "new"):
        d = folder / side
        flags = row["builds"][side]["flags"]
        options = [f for f in flags if f.startswith(("-std=", "-fpack-struct="))]
        operands.append(
            snapshot(
                d / "libpilot.so",
                [d / "api.h"],
                version=side,
                is_cxx=False,
                backend=backend,
                compiler="gcc",
                gcc_options=" ".join(options),
                public_dump=True,
            )
        )
    result = CHECKER.judge(operands[0], operands[1])
    moved = row["size_and_offset"]["old"] != row["size_and_offset"]["new"]
    if moved:
        if result.verdict != "BREAKING" or not any(
            f.kind == "TYPE_FIELD_OFFSET_CHANGED"
            and f.symbol == "Row"
            and f.field_name == "value"
            for f in result.findings
        ):
            raise ValueError(f"packing flag did not expose the moved field: {result}")
    elif result.verdict != "NO_CHANGE" or result.findings:
        raise ValueError(f"packing control produced a finding: {result}")
    row["with_options"] = _receipt(result)
    return row


def _compare(
    root: Path, backend: str, binary: str, *, source: bool = False, expected: int = 0
) -> dict[str, Any]:
    args: list[str | Path] = [
        "compare",
        root / "old" / binary,
        root / "new" / binary,
        "--set",
        "compile.lang=c",
        "--set",
        f"compile.frontend={backend}",
    ]
    for side in ("old", "new"):
        folder = root / side
        args.extend(["--header", f"{side}={folder / 'api.h'}"])
        if source:
            args.extend(
                [
                    "--sources",
                    f"{side}={folder}",
                    "--build-info",
                    f"{side}={folder / 'compile_commands.json'}",
                ]
            )
    if source:
        args.extend(["--depth", "source"])
    path = root / ("source.json" if source else binary + ".json")
    _cli(*args, "-o", f"json={path}", expected=expected)
    report = json.loads(path.read_text())
    layers = {row["layer"]: row["status"] for row in report["layer_coverage"]}
    requested = {
        "L0": "present",
        "L1": "present" if binary == "debug.so" else "not_collected",
        "L2": "present",
        "L4_source_abi": "present" if source else "not_collected",
    }
    if any(layers.get(k) != v for k, v in requested.items()):
        raise ValueError(f"unexpected evidence in {path}: {layers}")
    if report["exit"]["code"] != expected:
        raise ValueError(f"inconsistent gate in {path}")
    return report


def _observe_client(folder: Path, client: str, expected: tuple[int, int]) -> list[int]:
    executable = (folder / "client").resolve()
    subprocess.run(
        [
            "gcc",
            "-O2",
            "-std=c17",
            "-x",
            "c",
            "-",
            "-x",
            "none",
            "./libpilot.so",
            "-o",
            executable,
        ],
        input=client,
        text=True,
        cwd=folder / "old",
        check=True,
        timeout=30,
    )
    values = [
        subprocess.run(
            [executable], cwd=folder / side, timeout=10, check=False
        ).returncode
        for side in ("old", "new")
    ]
    if tuple(values) != expected:
        raise ValueError(f"frozen client: {values} != {expected}")
    return values


def variadic(root: Path, backend: str, *, change: bool) -> dict[str, Any]:
    """The old machine caller places 17 in XMM0 and a sentinel in RSI.

    A new callee consuming int instead of double reads the sentinel. No C
    client is compiled to perform an invalid va_arg call. A harmless body
    rewrite changes machine code while keeping the old argument protocol.
    """
    folder = root / ("variadic-break" if change else "variadic-control")
    folder.mkdir()
    header = "int entry(unsigned key, ...);\n"
    for side in ("old", "new"):
        ty = "int" if change and side == "new" else "double"
        qualifier = "volatile " if not change and side == "new" else ""
        body = (
            '#include "api.h"\n#include <stdarg.h>\n'
            "int entry(unsigned key, ...) { va_list ap; va_start(ap,key); "
            f"{qualifier}{ty} value = va_arg(ap,{ty}); "
            "va_end(ap); return (int)value; }\n"
        )
        d = folder / side
        d.mkdir()
        (d / "api.h").write_text(header)
        (d / "api.c").write_text(body)
        subprocess.run(
            [
                "gcc",
                "-O2",
                "-std=c17",
                "-shared",
                "-fPIC",
                "-gdwarf-5",
                "api.c",
                "-o",
                "debug.so",
            ],
            cwd=d,
            check=True,
            timeout=30,
        )
        subprocess.run(
            ["strip", "--strip-all", "-o", "libpilot.so", "debug.so"],
            cwd=d,
            check=True,
            timeout=30,
        )
    client = frozen_register_client(
        (
            "mov $1,%edi",
            "mov $29,%esi",
            "mov $17,%edx",
            "cvtsi2sd %edx,%xmm0",
            "mov $1,%eax",
        ),
        (),
    )
    values = _observe_client(folder, client, (17, 29 if change else 17))
    reports = {}
    for profile, lib in (("L2", "libpilot.so"), ("L1+L2", "debug.so")):
        report = _compare(folder, backend, lib)
        notes = [
            s
            for s in report["analysis_assurance"]["notes"]
            if "variadic argument protocols" in s
        ]
        if (
            report["verdict"] != "NO_CHANGE"
            or report["changes"]
            or len(notes) != 1
            or "entry" not in notes[0]
        ):
            raise ValueError(
                f"expected one scope note without a claimed break: {profile}, {notes}, {report['changes']}"
            )
        reports[profile] = {"verdict": report["verdict"], "scope": notes[0]}
    return {"old_client": values, "protocol_changed": change, "reports": reports}


def macro(root: Path, backend: str, *, change: bool) -> dict[str, Any]:
    """Exercise a public arity change and a private macro edit."""
    folder = root / ("macro-break" if change else "macro-control")
    folder.mkdir()
    accepted = []
    for side in ("old", "new"):
        d = folder / side
        arity = change and side == "new"
        definition = "GET(p, shift) ((p) + (shift))" if arity else "GET(p) (p)"
        private = 2 if not change and side == "new" else 1
        source = Source(
            f"#define {definition}\nint entry(void);\n",
            f'#include "api.h"\n#define PRIVATE {private}\nint entry(void) {{return 17;}}\n',
        )
        build = _build(d, source)
        args = ["gcc", *build["flags"], "pilot.c", "-o", "libpilot.so"]
        (d / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "file": str((d / "pilot.c").resolve()),
                        "directory": str(d.resolve()),
                        "arguments": args,
                    }
                ]
            )
        )
        client = '#include "api.h"\nint main(void) { return GET(entry()); }\n'
        proc = subprocess.run(
            ["gcc", "-std=c17", "-Werror", "-fsyntax-only", "-x", "c", "-"],
            input=client,
            text=True,
            capture_output=True,
            cwd=d,
            timeout=30,
        )
        if proc.returncode != int(arity) or (arity and "GET" not in proc.stderr):
            raise ValueError(f"unexpected client diagnostic: {proc.stderr}")
        accepted.append(proc.returncode == 0)
    values = _observe_client(folder, client, (17, 17))
    l2 = _compare(folder, backend, "libpilot.so")
    l4 = _compare(
        folder, backend, "libpilot.so", source=True, expected=2 if change else 0
    )
    # CastXML records includes and body dependencies but lacks some type
    # edges. ADR-038 requires a coverage warning even for the private control.
    control = "NO_CHANGE"
    expected_findings = [("public_macro_value_changed", "GET")] if change else []
    if backend == "castxml":
        control = "COMPATIBLE_WITH_RISK"
        expected_findings.append(("source_fact_coverage_incomplete", ""))
        for finding in l4["changes"]:
            if finding["kind"] == "source_fact_coverage_incomplete" and (
                "source_edges" not in finding["description"]
            ):
                raise ValueError(f"unexpected coverage gap: {finding}")
    findings = [(c["kind"], c["symbol"]) for c in l4["changes"]]
    if (
        l2["verdict"] != "NO_CHANGE"
        or l2["changes"]
        or l4["verdict"] != ("API_BREAK" if change else control)
        or sorted(findings) != sorted(expected_findings)
    ):
        raise ValueError(
            f"unexpected macro results: {l2['verdict']}, {l4['verdict']}, {findings}"
        )
    return {
        "old_client": values,
        "compiles": accepted,
        "L2": l2["verdict"],
        "L4": l4["verdict"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=["castxml", "clang"], default="castxml")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires Linux SysV AMD64")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = {
        "backend": args.backend,
        "packing": [packing(out, args.backend, n) for n in (1, 2, 4)],
        "variadic": [variadic(out, args.backend, change=v) for v in (False, True)],
        "macro": [macro(out, args.backend, change=v) for v in (False, True)],
    }
    (out / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
