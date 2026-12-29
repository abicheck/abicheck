# SPDX-License-Identifier: Apache-2.0
"""Replay two frozen TLS clients across GNU linker binding modes."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_elf_tls_interposition import (
    BASELINE,
    MODES,
    PROFILES,
    REPRESENTATIVES,
    SIDES,
)
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import observe_frozen_client

_HEADER = 'extern "C" int* left_tls();\nextern "C" int* right_tls();\n'
_CLIENT = r"""
#include <cstdio>
#include "api.h"

int main() {
    int* left = left_tls();
    int* right = right_tls();
    int original_left = *left;
    int original_right = *right;
    *left = 41;
    *right = 59;
    std::printf("%d %d %d %d %d\n", left == right, original_left,
                original_right, *left, *right);
}
"""

_FLAGS = {
    "default": (),
    "functions": ("-Wl,-Bsymbolic-functions",),
    "symbolic": ("-Wl,-Bsymbolic",),
}


def _provider(
    folder: Path, side: str, mode: str, compiler: str, *, release: bool = False
) -> dict[str, Any]:
    seed = 17 if side == "left" else 29
    body = (
        "return &shared_tls;"
        if release
        else ("int* volatile address = &shared_tls; return address;")
    )
    source = Source(
        f'extern "C" {{ extern thread_local int shared_tls; int* {side}_tls(); }}\n',
        f'#include "api.h"\nextern "C" {{ thread_local int shared_tls = {seed};\n'
        f"int* {side}_tls() {{ {body} }} }}\n",
        is_cxx=True,
    )
    artifact = _build(
        folder, source, compiler=compiler, extra_flags=("-fuse-ld=bfd", *_FLAGS[mode])
    )
    binary = folder / "libpilot.so"
    symbols = _readelf(binary, "--dyn-syms")
    [tls] = [
        line.split() for line in symbols.splitlines() if line.endswith(" shared_tls")
    ]
    if tls[2:6] != ["4", "TLS", "GLOBAL", "DEFAULT"]:
        raise ValueError(f"{folder}: TLS export changed: {tls}")
    dynamic = _readelf(binary, "--dynamic")
    symbolic = "(SYMBOLIC)" in dynamic or any(
        "(FLAGS)" in line and "SYMBOLIC" in line.split()
        for line in dynamic.splitlines()
    )
    slots = [
        line.split()
        for line in _readelf(binary, "--relocs").splitlines()
        if " R_X86_64_DTPMOD64 " in line or " R_X86_64_DTPOFF64 " in line
    ]
    if (
        symbolic != (mode == "symbolic")
        or len(slots) != 2
        or (
            {row[2] for row in slots} != {"R_X86_64_DTPMOD64", "R_X86_64_DTPOFF64"}
            or any("shared_tls" not in row for row in slots)
        )
    ):
        raise ValueError(
            f"{folder}: unexpected DT_SYMBOLIC or TLS module relocation: {slots}"
        )
    return {**artifact, "symbolic": symbolic, "tls_relocations": slots}


def _stage(path: Path, left: Path, right: Path) -> None:
    path.mkdir()
    (path / "libleft.so").hardlink_to(left / "libpilot.so")
    (path / "libright.so").hardlink_to(right / "libpilot.so")


def _freeze(release: Path, first: str) -> Path:
    binary = release / f"{first}-first"
    second = "right" if first == "left" else "left"
    order = [f"./lib{side}.so" for side in (first, second)]
    subprocess.run(
        ["g++", "-O2", "-std=c++17", "client.cpp", *order, "-o", binary.name],
        cwd=release,
        check=True,
        timeout=30,
    )
    needed = re.findall(
        r"Shared library: \[(\./lib(?:left|right)\.so)\]", _readelf(binary, "--dynamic")
    )
    if needed != order:
        raise ValueError(
            f"{binary}: dynamic dependency order {needed}, expected {order}"
        )
    return binary


def _compare(old: Path, new: Path, mode: str) -> dict[str, Any]:
    report = new / "l0.json"
    _cli(
        "compare",
        old / "libpilot.so",
        new / "libpilot.so",
        "--depth",
        "binary",
        "-o",
        f"json={report}",
        expected=1,
    )
    data = json.loads(report.read_text(encoding="utf-8"))
    expected = (
        {("symbolic_binding_mode_changed", "DT_SYMBOLIC")}
        if mode == "symbolic"
        else set()
    )
    discrepancies = {(change["kind"], change["symbol"]) for change in data["changes"]}
    if (
        discrepancies != expected
        or len(data["changes"]) != len(expected)
        or data["verdict"] != "UNCONFIRMED"
        or set(data["evidence_tiers"]) != {"elf"}
    ):
        raise ValueError(
            f"{new}: unexpected binary report {data['verdict']}, {data['changes']}"
        )
    return {"verdict": data["verdict"], "diagnostics": data["changes"]}


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    providers = {}
    released = {
        side: _provider(
            root / f"{side}-release", side, "default", compiler, release=True
        )
        for side in SIDES
    }
    modes = ("default", "symbolic") if compact else MODES
    for side in SIDES:
        for mode in modes:
            folder = root / f"{side}-{mode}"
            providers[side, mode] = {
                "elf": _provider(folder, side, mode, compiler),
                "L0": _compare(root / f"{side}-release", folder, mode),
            }

    release = root / "release"
    _stage(release, root / "left-release", root / "right-release")
    (release / "api.h").write_text(_HEADER, encoding="utf-8")
    (release / "client.cpp").write_text(_CLIENT, encoding="utf-8")
    clients = {side: _freeze(release, side) for side in SIDES}
    frozen = {
        side: sha256(binary.read_bytes()).hexdigest()
        for side, binary in clients.items()
    }
    for side, binary in clients.items():
        if observe_frozen_client(binary, release) != BASELINE.expected(side):
            raise ValueError(f"{binary}: unexpected release result")

    rows: dict[str, dict[str, Any]] = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        work = root / profile.name
        _stage(work, root / f"left-{profile.left}", root / f"right-{profile.right}")
        observed = {
            side: observe_frozen_client(binary, work)
            for side, binary in clients.items()
        }
        if any(observed[side] != profile.expected(side) for side in SIDES):
            raise ValueError(
                f"{profile.name}: unexpected frozen client results {observed}"
            )
        rows[profile.name] = {
            "representative": profile.representative.name,
            "native": observed,
            "L0": {
                side: providers[side, mode]["L0"]
                for side, mode in zip(SIDES, (profile.left, profile.right), strict=True)
            },
        }
    for row in rows.values():
        representative = rows[row["representative"]]
        if (
            row["native"] != representative["native"]
            or row["L0"] != representative["L0"]
        ):
            raise ValueError(
                f"representative {row['representative']} lost measured evidence"
            )
    if any(
        sha256(binary.read_bytes()).hexdigest() != frozen[side]
        for side, binary in clients.items()
    ):
        raise ValueError("a frozen TLS client changed during replay")
    return {
        "frozen": frozen,
        "mode": "compact" if compact else "audit",
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "released": released,
        "providers": {f"{side}-{mode}": row for (side, mode), row in providers.items()},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, compiler=args.compiler, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
