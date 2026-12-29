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

EXTENDED_VARIADIC_SHAPES = (
    "copy",
    "cross-tu",
    "indirect",
    "format-selector",
    "format-string",
)
VARIADIC_SOURCE_PROFILES = ("L2–L5", "L1–L5")
VARIADIC_SHAPES = (
    "direct",
    "conditional",
    "switch",
    "forwarded",
    *EXTENDED_VARIADIC_SHAPES,
)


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
    root: Path,
    backend: str,
    binary: str,
    *,
    source: bool = False,
    source_report: str = "source.json",
    expected: int = 0,
    replacement: str = "new",
    language: str = "c",
    operands: tuple[Path, Path] | None = None,
) -> dict[str, Any]:
    old_folder, new_folder = (
        operands if operands is not None else (root / "old", root / replacement)
    )
    args: list[str | Path] = [
        "compare",
        old_folder / binary,
        new_folder / binary,
        "--set",
        f"compile.lang={language}",
        "--set",
        f"compile.frontend={backend}",
    ]
    for side, folder in (("old", old_folder), ("new", new_folder)):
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
    path = root / (source_report if source else binary + ".json")
    if replacement != "new":
        path = path.with_name(f"{replacement}-{path.name}")
    _cli(*args, "-o", f"json={path}", expected=expected)
    report = json.loads(path.read_text())
    layers = {row["layer"]: row["status"] for row in report["layer_coverage"]}
    requested = {
        "L0": "present",
        "L1": "present" if binary == "debug.so" else "not_collected",
        "L2": "present",
        "L4_source_abi": "present" if source else "not_collected",
    }
    if source:
        requested.update(L3_build="present", L5_source_graph="present")
    if any(layers.get(k) != v for k, v in requested.items()):
        raise ValueError(f"unexpected evidence in {path}: {layers}")
    if report["exit"]["code"] != expected:
        raise ValueError(f"inconsistent gate in {path}")
    return report


def _observe_client(
    folder: Path, client: str, expected: tuple[int, int], *, name: str = "client"
) -> list[int]:
    executable = (folder / name).resolve()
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


def _variadic_body(ty: str, qualifier: str, shape: str, *, extra: bool) -> str:
    prefix = '#include "api.h"\n#include <stdarg.h>\n'
    start = "int entry(unsigned key, ...) { va_list ap; va_start(ap,key); "
    finish = "va_end(ap); return (int)value;"
    if shape == "direct":
        return (
            prefix + start + f"{qualifier}{ty} value = va_arg(ap,{ty}); {finish} }}\n"
        )
    if shape == "switch":
        return (
            prefix
            + start
            + "switch (key) { "
            + (f"case 2: {{ int value = va_arg(ap,int); {finish} }} " if extra else "")
            + f"case 1: {{ {ty} value = va_arg(ap,{ty}); {finish} }} "
            + "default: { va_end(ap); return -1; } } }\n"
        )
    if shape in {"forwarded", "indirect"}:
        prefix += f"static {ty} reader(va_list list) {{ return va_arg(list, {ty}); }}\n"
    if shape == "cross-tu":
        prefix += f'__attribute__((visibility("hidden"))) {ty} reader(va_list);\n'
    expr = "reader(ap)" if shape in {"forwarded", "cross-tu"} else f"va_arg(ap,{ty})"
    if shape == "indirect":
        start += f"{ty} (*const consume)(va_list) = reader; "
        expr = "consume(ap)"
    if shape == "copy":
        start += "va_list copy; va_copy(copy,ap); "
        expr = f"va_arg(copy,{ty})"
        finish = "va_end(copy); " + finish
    guard1, guard2 = "key == 1", "key == 2"
    if shape == "format-selector":
        start = start.replace("unsigned key", "const char *key")
        guard1, guard2 = '!__builtin_strcmp(key,"%f")', '!__builtin_strcmp(key,"%d")'
    selected = f"{ty} value = {expr}; {finish}"
    additional = (
        f"int value = va_arg({'copy' if shape == 'copy' else 'ap'},int); {finish}"
    )
    if shape == "format-string":
        prefix += "#include <stdio.h>\n"
        fmt = "%f" if ty == "double" else "%d"
        selected = f'char b[32]; int value = __builtin_vsnprintf(b,32,"{fmt}",ap); va_end(ap); return value < 0 ? -1 : b[0];'
        additional = 'char b[32]; int value = __builtin_vsnprintf(b,32,"%d",ap); va_end(ap); return value < 0 ? -1 : b[0];'
    return (
        prefix
        + start
        + (f"if ({guard2}) {{ {additional} }} " if extra else "")
        + f"if ({guard1}) {{ {selected} }} "
        + ("va_end(copy); " if shape == "copy" else "")
        + "va_end(ap); return -1; }\n"
    )


def variadic(
    root: Path, backend: str, *, change: bool, shape: str = "direct"
) -> dict[str, Any]:
    """The old machine caller places 17 in XMM0 and a sentinel in RSI.

    A new callee consuming int instead of double reads the sentinel. No C
    client is compiled to perform an invalid va_arg call. A harmless body
    rewrite changes machine code while keeping the old argument protocol.
    """
    folder = root / ("variadic-break" if change else "variadic-control")
    folder.mkdir(parents=True)
    header = f"int entry({'const char *' if shape == 'format-selector' else 'unsigned '}key, ...);\n"
    for side in ("old", "new"):
        ty = "int" if change and side == "new" else "double"
        qualifier = "volatile " if not change and side == "new" else ""
        body = _variadic_body(ty, qualifier, shape, extra=not change and side == "new")
        d = folder / side
        d.mkdir()
        (d / "api.h").write_text(header)
        (d / "api.c").write_text(body)
        args = [
            "gcc",
            "-O2",
            "-std=c17",
            "-shared",
            "-fPIC",
            "-gdwarf-5",
            "api.c",
            "-o",
            "debug.so",
        ]
        _compile_database(
            d, "api.c", args, extra_sources=("reader.c",) if shape == "cross-tu" else ()
        )
        if shape == "cross-tu":
            (d / "reader.c").write_text(
                "#include <stdarg.h>\n"
                f'__attribute__((visibility("hidden"))) {ty} reader(va_list list) {{ return va_arg(list, {ty}); }}\n'
            )
            args.insert(-2, "reader.c")
        subprocess.run(args, cwd=d, check=True, timeout=30)
        subprocess.run(
            ["strip", "--strip-all", "-o", "libpilot.so", "debug.so"],
            cwd=d,
            check=True,
            timeout=30,
        )
    key = (
        (
            ".pushsection .rodata",
            ".Lformat: .byte 37,102,0",
            ".popsection",
            "leaq .Lformat(%rip),%rdi",
        )
        if shape == "format-selector"
        else ("mov $1,%edi",)
    )
    client = frozen_register_client(
        (
            *key,
            "mov $29,%esi",
            "mov $17,%edx",
            "cvtsi2sd %edx,%xmm0",
            "mov $1,%eax",
        ),
        (),
    )
    old_value, changed_value = (49, 50) if shape == "format-string" else (17, 29)
    values = _observe_client(
        folder, client, (old_value, changed_value if change else old_value)
    )
    new_format = None
    if shape != "direct" and not change:
        new_format = _observe_client(
            folder,
            '#include "api.h"\nint main(void) { return entry('
            + ('"%d"' if shape == "format-selector" else "2")
            + ",29); }\n",
            (255, changed_value),
            name="new-format-client",
        )
    reports = {}
    source_description = None
    for profile, lib, source in (
        ("L2", "libpilot.so", False),
        ("L1+L2", "debug.so", False),
        (VARIADIC_SOURCE_PROFILES[0], "libpilot.so", True),
        (VARIADIC_SOURCE_PROFILES[1], "debug.so", True),
    ):
        report = _compare(
            folder,
            backend,
            lib,
            source=source,
            source_report="source-stripped.json"
            if lib == "libpilot.so"
            else "source.json",
        )
        notes = [
            s
            for s in report["analysis_assurance"]["notes"]
            if "variadic argument protocols" in s
        ]
        detected = source and backend == "clang" and change
        expected = (
            [("source_variadic_read_type_changed", "entry", "double", "int")]
            if detected
            else []
        )
        context = [
            c
            for c in report["changes"]
            if shape in {"forwarded", "cross-tu", "indirect"}
            and source
            and c["kind"] == "public_to_internal_dependency"
            and c["symbol"] == "entry"
            and c.get("new_value") == "reader"
            and c.get("cross_source_evolution") == "persistent"
            and c.get("gate_contribution") == 0
        ]
        protocol_findings = [c for c in report["changes"] if c not in context]
        findings = [
            (c["kind"], c["symbol"], c.get("old_value"), c.get("new_value"))
            for c in protocol_findings
        ]
        if (
            report["verdict"] != ("COMPATIBLE_WITH_RISK" if detected else "NO_CHANGE")
            or findings != expected
            or len(notes) != 1
            or "entry" not in notes[0]
        ):
            raise ValueError(
                f"unexpected variadic result: {profile}, {notes}, {report['changes']}"
            )
        if (
            detected
            and shape != "direct"
            and protocol_findings[0].get("field_name")
            != (
                'parameter[0] == "%f"'
                if shape == "format-selector"
                else "parameter[0] == 1"
            )
        ):
            raise ValueError(f"wrong variadic selector: {report['changes']}")
        if detected:
            description = protocol_findings[0]["description"]
            if source_description is not None and source_description != description:
                raise ValueError("DWARF changed the variadic diagnostic text")
            source_description = description
        reports[profile] = {
            "verdict": report["verdict"],
            "scope": notes[0],
            "findings": findings,
            **({"context_findings": [c["kind"] for c in context]} if context else {}),
        }
    return {
        "old_client": values,
        "protocol_changed": change,
        "reports": reports,
        **({"new_format_client": new_format} if new_format is not None else {}),
    }


def _compile_database(
    folder: Path, source: str, args: list[str], *, extra_sources: tuple[str, ...] = ()
) -> None:
    (folder / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "file": str((folder / filename).resolve()),
                    "directory": str(folder.resolve()),
                    "arguments": [filename if arg == source else arg for arg in args],
                }
                for filename in (source, *extra_sources)
            ]
        )
    )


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
        _compile_database(d, "pilot.c", args)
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
    code = 2 if change else 0
    l2 = _compare(folder, backend, "libpilot.so", expected=code)
    l4 = _compare(folder, backend, "libpilot.so", source=True, expected=code)
    wanted = [("public_macro_value_changed", "GET")] if change else []
    for level in (l2, l4):
        findings = [(c["kind"], c["symbol"]) for c in level["changes"]]
        if (
            level["verdict"] != ("API_BREAK" if change else "NO_CHANGE")
            or findings != wanted
        ):
            raise ValueError(
                f"unexpected macro results: {level['verdict']}, {findings}"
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
        "variadic_selectors": {
            shape: [
                variadic(out / shape, args.backend, change=v, shape=shape)
                for v in (False, True)
            ]
            for shape in VARIADIC_SHAPES[1:]
        },
        "macro": [macro(out, args.backend, change=v) for v in (False, True)],
    }
    (out / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
