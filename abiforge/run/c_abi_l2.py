# SPDX-License-Identifier: Apache-2.0
"""Generate stripped ELF libraries and replay their C ABI with a frozen C client."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from abicheck.serialization import load_snapshot
from abiforge.run.c_abi_l2_native import (
    NATIVE_COMPATIBLE,
    NATIVE_FINDINGS,
    build_native,
    check_lowering,
    language_standard,
)

FAMILIES = {
    "callback_object": ("control", "explicit_default", "convention"),
    "bit_field": ("control", "field_order"),
    "dependency_record": ("private_layout", "field_order"),
    "go_bridge": ("private_layout", "argument_width"),
    **dict.fromkeys(NATIVE_FINDINGS, ("control", "break")),
}
_C_LINKAGE = """#ifdef __cplusplus
extern "C" {
#endif
%s
#ifdef __cplusplus
}
#endif
"""

_CALLBACK_CLIENT = "int main(void) { return hook(17); }\n"
_DEP_CLIENT = """int main(void) {
    struct Packet packet = {.left = 17, .right = 29};
    return read_left(&packet);
}
"""
_GO_CLIENT = "int main(void) { return bridge_value(-1); }\n"
_CODEC_DECL = 'extern "C" __attribute__((visibility("default"))) int codec_bias(void)'

_EXPECTED = {
    ("callback_object", "convention"): {("var_type_changed", "hook")},
    ("bit_field", "field_order"): {("type_field_offset_changed", "Packet")},
    ("dependency_record", "field_order"): {("type_field_offset_changed", "Packet")},
    ("go_bridge", "argument_width"): {("func_params_changed", "bridge_value")},
    **{(family, "break"): {finding} for family, finding in NATIVE_FINDINGS.items()},
}


def _cli(*args: str | Path, expected: int = 0) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "abicheck", *args],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != expected:
        raise ValueError(
            f"{args[0]} returned {result.returncode}, expected {expected}\n"
            f"{result.stdout}\n{result.stderr}"
        )


def _build_callback(folder: Path, variant: str, cc: str) -> str:
    attr = {
        "explicit_default": "__attribute__((sysv_abi)) ",
        "convention": "__attribute__((ms_abi)) ",
    }.get(variant, "")
    decl = f"int ({attr}*hook)(int)"
    (folder / "api.h").write_text(f"extern {decl};\n")
    body = "value + 0" if variant == "control" else "value"
    (folder / "api.c").write_text(
        '#include "api.h"\n'
        f"static {attr}int invoke(int value) {{ return {body}; }}\n"
        f"{decl} = invoke;\n"
    )
    subprocess.run(
        [cc, "-shared", "-fPIC", "-s", "api.c", "-o", "libbridge.so"],
        cwd=folder,
        check=True,
    )
    return _CALLBACK_CLIENT


def _build_bit_field(folder: Path, variant: str, cc: str) -> str:
    fields = ("right", "left") if variant == "field_order" else ("left", "right")
    members = " ".join(f"unsigned int {field} : 8;" for field in fields)
    (folder / "api.h").write_text(
        f"struct Packet {{ {members} }};\nint read_left(const struct Packet *);\n"
    )
    body = "0 + packet->left" if variant == "control" else "packet->left"
    (folder / "api.c").write_text(
        '#include "api.h"\n'
        '_Static_assert(sizeof(struct Packet) == 4, "unchanged aggregate size");\n'
        f"int read_left(const struct Packet *packet) {{ return {body}; }}\n"
    )
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return _DEP_CLIENT


def _build_dependency(folder: Path, variant: str, cxx: str) -> str:
    (folder / "dependency").mkdir(exist_ok=True)
    fields = (
        "int right; int left;" if variant == "field_order" else "int left; int right;"
    )
    (folder / "dependency" / "codec.h").write_text(
        f"#pragma once\nstruct Packet {{ {fields} }};\n"
    )
    (folder / "api.h").write_text(
        '#include "dependency/codec.h"\n'
        + _C_LINKAGE % "int read_left(const struct Packet *packet);"
    )
    private_field = "long extra;" if variant == "private_layout" else ""
    (folder / "codec.cpp").write_text(
        '#include "dependency/codec.h"\n'
        'extern "C" int bias(void);\n'
        f"namespace {{ struct State {{ int bias; {private_field} }}; }}\n"
        f"{_CODEC_DECL} {{ State state{{bias()}}; return state.bias; }}\n"
    )
    (folder / "bias.cpp").write_text(
        'extern "C" __attribute__((visibility("default"))) int bias(void) { return 0; }\n'
    )
    (folder / "bridge.cpp").write_text(
        '#include "api.h"\n'
        f"{_CODEC_DECL};\n"
        '__attribute__((visibility("default"))) '
        "int read_left(const struct Packet *packet) { return packet->left + codec_bias(); }\n"
    )
    build = [cxx, "-shared", "-fPIC", "-fvisibility=hidden", "-s"]
    rpath = "-Wl,-rpath,$ORIGIN"
    for source, output, flags in (
        ("bias.cpp", "libbias.so", []),
        ("codec.cpp", "libcodec.so", ["-L.", "-lbias", rpath]),
        ("bridge.cpp", "libbridge.so", ["-L.", "-lcodec", rpath]),
    ):
        subprocess.run([*build, source, *flags, "-o", output], cwd=folder, check=True)
    return _DEP_CLIENT


def _build_go(folder: Path, variant: str, cc: str, go: str) -> str:
    c_type = "long long" if variant == "argument_width" else "int"
    go_type = "C.longlong" if variant == "argument_width" else "C.int"
    (folder / "api.h").write_text(f"int bridge_value({c_type} value);\n")
    extra = "count uint64" if variant == "private_layout" else ""
    (folder / "bridge.go").write_text(
        'package main\nimport "C"\n'
        f"type state struct {{ marker C.int; {extra} }}\n"
        "//export bridge_value\n"
        f"func bridge_value(value {go_type}) C.int {{\n"
        "    item := state{marker: 17}\n"
        "    if value != -1 { return 29 }; return item.marker\n}\n"
        "func main() {}\n"
    )
    export_map = folder / "exports.map"
    export_map.write_text("{ global: bridge_value; local: *; };\n")
    # Go invokes its external linker from a build directory. Use an absolute
    # script path without quoting it through two separate Go flag parsers.
    with tempfile.TemporaryDirectory(prefix="abiforge-cgo-", dir="/tmp") as temp:
        link_map = shutil.copyfile(export_map, Path(temp) / export_map.name)
        subprocess.run(
            [
                go,
                "build",
                "-buildmode=c-shared",
                f"-ldflags=-s -w -extldflags=-Wl,--version-script={link_map}",
                "-o",
                "libbridge.so",
                "bridge.go",
            ],
            env={
                **os.environ,
                "CGO_ENABLED": "1",
                "GOCACHE": os.environ.get("GOCACHE")
                or str(folder.parent.parent / "go-cache"),
            },
            cwd=folder,
            check=True,
        )
    # The compiler rejects a facade declaration that disagrees with cgo's export.
    (folder / "verify.c").write_text('#include "libbridge.h"\n#include "api.h"\n')
    subprocess.run([cc, "-fsyntax-only", "verify.c"], cwd=folder, check=True)
    return _GO_CLIENT


def _callback_convention(folder: Path, cc: str, source: str, call: bool) -> bool:
    ir = subprocess.check_output(
        [cc, "-S", "-emit-llvm", source, "-o", "-"], cwd=folder, text=True
    )
    pattern = (
        r"^\s*%\w+ = call (.*)i32 %\w+\(" if call else r"^define (.*)i32 @invoke\("
    )
    entry = re.search(pattern, ir, re.MULTILINE)
    if entry is None:
        raise ValueError(
            f"no callback {'call' if call else 'definition'} in {source} IR"
        )
    return "win64cc" in entry[1].split()


def _operand_args(folder: Path, family: str, prefix: str = "") -> list[str | Path]:
    args: list[str | Path] = ["-H", f"{prefix}{folder / 'api.h'}"]
    if family == "dependency_record":
        args.extend(["-H", f"{prefix}{folder / 'dependency' / 'codec.h'}"])
    return args


def _check_dependency(snapshot: Path) -> dict[str, object]:
    info = load_snapshot(snapshot).dependency_info
    root = snapshot.parent
    links = [("libbridge.so", "libcodec.so"), ("libcodec.so", "libbias.so")]
    observed = (
        set()
        if info is None
        else {(edge["consumer"], edge["provider"]) for edge in info.edges}
    )
    paths = {
        (str(root / consumer), str(root / provider)) for consumer, provider in links
    }
    if (
        info is None
        or not paths <= observed
        or info.bindings_summary.get("resolved_ok") != len(links)
    ):
        raise ValueError(
            f"{snapshot}: codec dependency or its imported symbol did not resolve"
        )
    if info.unresolved or info.missing_symbols:
        raise ValueError(f"{snapshot}: unresolved dependency or import")
    return {
        "edges": links,
        "resolved_imports": len(links),
    }


def _check_report(
    report: Path,
    verdict: str,
    required: set[tuple[str, str]],
    comparison_args: list[str | Path],
) -> set[tuple[str, str]]:
    _cli(
        "compare",
        *comparison_args,
        "-o",
        f"json={report}",
        expected=4 if verdict == "BREAKING" else 0,
    )
    data = json.loads(report.read_text())
    changes = {(row["kind"], row["symbol"]) for row in data["changes"]}
    if data["verdict"] != verdict or required - changes or (not required and changes):
        raise ValueError(f"{report}: {data['verdict']}, {sorted(changes)}")
    layers = {row["layer"]: row["status"] for row in data["layer_coverage"]}
    if layers.get("L2") != "present" or layers.get("L1") != "not_collected":
        raise ValueError(f"{report}: expected L2 headers and no L1 debug info")
    return changes


def run(
    out: Path,
    frontend: str,
    families: tuple[str, ...] = tuple(FAMILIES),
    *,
    cc: str = "clang",
    cxx: str = "c++",
    go: str = "go",
) -> dict[str, object]:
    """Check compiler/runtime witnesses, L2 findings, and the public exit code."""
    if (sys.platform, platform.machine()) != ("linux", "x86_64"):
        raise ValueError("the witnesses require native Linux x86-64")
    out = out.resolve()
    receipt_path = out / "receipt.json"
    receipt_path.unlink(missing_ok=True)
    rows: dict[str, object] = {}
    for family in families:
        standard = language_standard(family)
        config = [
            "--set",
            f"compile.frontend={frontend}",
            "--set",
            "compile.lang=c",
            "--set",
            f"compile.std={standard}",
        ]
        exe = out / family / "client"
        baseline = exe.parent / "old"
        deps = ["--follow-deps"] if family == "dependency_record" else []
        for variant in ("old", *FAMILIES[family]):
            folder = exe.parent / variant
            folder.mkdir(parents=True, exist_ok=True)
            probe = None
            if family in NATIVE_FINDINGS:
                probe = build_native(folder, family, variant, cc)
                client = probe.client
            elif family == "callback_object":
                client = _build_callback(folder, variant, cc)
            elif family == "bit_field":
                client = _build_bit_field(folder, variant, cc)
            elif family == "dependency_record":
                client = _build_dependency(folder, variant, cxx)
            else:
                client = _build_go(folder, variant, cc, go)
            if variant == "old":
                (folder / "client.c").write_text('#include "api.h"\n' + client)
                subprocess.run(
                    [
                        cc,
                        f"-std={standard}",
                        "client.c",
                        "-L.",
                        "-lbridge",
                        "-o",
                        exe,
                    ],
                    cwd=folder,
                    check=True,
                )
            required = _EXPECTED.get((family, variant), set())
            verdict = "NO_CHANGE"
            if required:
                verdict = "COMPATIBLE" if family in NATIVE_COMPATIBLE else "BREAKING"
            witness: dict[str, object] = {"language_standard": standard}
            if probe is not None and (
                lowering := check_lowering(folder, family, cc, probe)
            ):
                witness["llvm_definition"] = lowering
            if family == "callback_object":
                provider_cc = _callback_convention(folder, cc, "api.c", call=False)
                client_cc = _callback_convention(baseline, cc, "client.c", call=True)
                if client_cc or provider_cc != bool(required):
                    raise ValueError(
                        f"{family}/{variant}: unexpected LLVM calling convention"
                    )
                witness["client_convention"] = "sysv"
                witness["provider_convention"] = "win64" if provider_cc else "sysv"
            # A mismatched indirect call is undefined. The IR is its oracle.
            if variant != "convention":
                result = subprocess.run(
                    [exe],
                    env={**os.environ, "LD_LIBRARY_PATH": str(folder)},
                    text=True,
                    capture_output=True,
                    check=False,
                )
                code = result.returncode
                expected = 29 if verdict == "BREAKING" else 17
                if variant == "break" and family in {"symbol_version", "visibility"}:
                    expected = 1 if family == "symbol_version" else 127
                    message = (
                        "WITNESS_1"
                        if family == "symbol_version"
                        else "undefined symbol: entry"
                    )
                    if message not in result.stderr:
                        raise ValueError(
                            f"{folder}: expected loader failure: {result.stderr}"
                        )
                    witness["loader_error"] = result.stderr.strip()
                if code != expected:
                    raise ValueError(
                        f"{family}/{variant}: frozen C client returned {code}, expected {expected}"
                    )
                witness["client_exit"] = code

            snapshot = folder / "snapshot.json"
            _cli(
                "dump",
                folder / "libbridge.so",
                *_operand_args(folder, family),
                *config,
                *deps,
                "-o",
                snapshot,
            )
            captured = load_snapshot(snapshot)
            profile = captured.ast_toolchain or {}
            if (
                captured.elf is None
                or captured.elf.machine != "EM_X86_64"
                or captured.elf.elf_class != 64
                or profile.get("target_triple_effective", "").partition("-")[0]
                != "x86_64"
                or profile.get("target_pointer_width") != "64"
                or profile.get("target_endianness") != "little"
            ):
                raise ValueError(
                    f"{snapshot}: ELF and headers must establish the x86-64 LP64 profile"
                )
            if deps:
                witness["dependency"] = _check_dependency(snapshot)
            if variant != "old":
                stored = _check_report(
                    folder / "report.json",
                    verdict,
                    required,
                    [baseline / "snapshot.json", snapshot],
                )
                live = _check_report(
                    folder / "report-live.json",
                    verdict,
                    required,
                    [
                        baseline / "libbridge.so",
                        folder / "libbridge.so",
                        *_operand_args(baseline, family, "old="),
                        *_operand_args(folder, family, "new="),
                        *config,
                        *deps,
                    ],
                )
                if live != stored:
                    raise ValueError(
                        f"{family}/{variant}: live and stored findings differ"
                    )
                if family == "vector" and {
                    "handle_type_changed",
                    "declaration_renamed",
                } & {kind for kind, _ in live}:
                    raise ValueError(
                        f"{family}/{variant}: a vector size is not a declaration or handle"
                    )
                witness.update(
                    verdict=verdict,
                    findings=sorted(live),
                )
            rows[f"{family}/{variant}"] = witness
    receipt: dict[str, object] = {
        "frontend": frontend,
        "target": "linux-x86_64",
        "cases": rows,
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--frontend", choices=("castxml", "clang"), required=True)
    parser.add_argument("--family", choices=tuple(FAMILIES), action="append")
    parser.add_argument("--cc", default="clang")
    parser.add_argument("--cxx", default="c++")
    parser.add_argument("--go", default="go")
    args = parser.parse_args()
    run(
        args.out,
        args.frontend,
        tuple(args.family or FAMILIES),
        cc=args.cc,
        cxx=args.cxx,
        go=args.go,
    )


if __name__ == "__main__":
    main()
