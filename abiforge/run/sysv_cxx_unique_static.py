# SPDX-License-Identifier: Apache-2.0
"""Replay an old GNU template-static client across glibc link namespaces."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_unique_static import (
    PROFILES,
    SIDES,
    SYMBOL,
    Profile,
    binding,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx, observe_frozen_client
from abiforge.run.sysv_elf_tls_interposition import _stage

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const bool separate = std::strcmp(argv[1], "separate") == 0;
    if (!separate && std::strcmp(argv[1], "same") != 0) return 2;
    constexpr int mode = RTLD_NOW | RTLD_LOCAL;
    void* left = dlopen("./libleft.so", mode);
    void* right = separate ? dlmopen(LM_ID_NEWLM, "./libright.so", mode)
                           : dlopen("./libright.so", mode);
    if (!left || !right) return 3;
    Lmid_t left_id, right_id;
    if (dlinfo(left, RTLD_DI_LMID, &left_id) || dlinfo(right, RTLD_DI_LMID, &right_id))
        return 4;
    if (left_id != LM_ID_BASE || (left_id != right_id) != separate) return 5;

    using Access = int* (*)();
    auto left_access = reinterpret_cast<Access>(dlsym(left, "left_counter"));
    auto right_access = reinterpret_cast<Access>(dlsym(right, "right_counter"));
    if (!left_access || !right_access) return 6;
    int* a = left_access();
    int* b = right_access();
    const int a_before = *a, b_before = *b;
    *a = 41;
    *b = 59;
    std::printf("%d %d %d %d %d %d\n",
                left_id != right_id, a == b, a_before, b_before, *a, *b);
}
"""


def _provider(
    folder: Path, side: str, *, unique: bool, release: bool = False
) -> dict[str, Any]:
    header = (
        "template<int> struct Counter { static inline int value = 17; };\n"
        f'extern "C" int* {side}_counter();\n'
    )
    body = (
        "return &Counter<7>::value;"
        if release
        else "int* volatile result = &Counter<7>::value; return result;"
    )
    artifact = _build(
        folder,
        Source(
            header,
            f'#include "api.h"\nextern "C" int* {side}_counter() {{ {body} }}\n',
            is_cxx=True,
        ),
        compiler="g++",
        extra_flags=() if unique else ("-fno-gnu-unique",),
    )
    observed = audit_counter_binding(folder / "libpilot.so", unique=unique)
    return {**artifact, "binding": observed, "symbol": SYMBOL}


def audit_counter_binding(binary: Path, *, unique: bool) -> str:
    symbols = _readelf(binary, "--dyn-syms")
    [symbol] = [
        line.split() for line in symbols.splitlines() if line.endswith(f" {SYMBOL}")
    ]
    raw_binding = " ".join(symbol[4:-3])
    # GNU ld may retain the System V OSABI byte while emitting binding 10.
    observed = "UNIQUE" if raw_binding == "<OS specific>: 10" else raw_binding
    if (
        symbol[2:4] != ["4", "OBJECT"]
        or symbol[-3] != "DEFAULT"
        or observed != ("UNIQUE" if unique else "WEAK")
    ):
        raise ValueError(f"{binary}: unexpected template static binding {symbol}")
    return observed


def _freeze(root: Path, compiler: str) -> Path:
    unit = root / "frozen.cpp"
    unit.write_text(_CLIENT, encoding="utf-8")
    binary = root / "frozen"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", unit.name, "-ldl", "-o", binary.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(binary, "--dynamic")
    if "libleft.so" in dynamic or "libright.so" in dynamic:
        raise ValueError(f"{binary}: a provider became a startup dependency")
    return binary


def _compare(old: Path, new: Path, unique: bool) -> dict[str, Any]:
    kind = "symbol_binding_lost_unique"
    report = compare_stripped_cxx(
        old,
        new,
        new,
        headers=False,
        expected=1,
        unconfirmed_kinds=() if unique else (kind,),
    )
    changes = report["changes"]
    if not unique and (
        len(changes) != 1
        or changes[0]["symbol"] != SYMBOL
        or changes[0]["old_value"] != "unique"
        or changes[0]["new_value"] != "weak"
        or changes[0]["description"]
        != f"Symbol binding lost GNU_UNIQUE: {SYMBOL} — namespace-local coalescing removed"
    ):
        raise ValueError(f"{new}: unexpected L0 reports {changes}")
    return {"verdict": report["verdict"], "diagnostics": changes}


def _observe(frozen: Path, stage: Path, profile: Profile) -> tuple[int, ...]:
    measured = observe_frozen_client(frozen, stage, profile.scope)
    if measured != profile.observed:
        raise ValueError(
            f"{stage}/{profile.scope}: observed {measured}, expected {profile.observed}"
        )
    return measured


def replay(root: Path, *, client_compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    releases = {
        side: _provider(root / f"{side}-released", side, unique=True, release=True)
        for side in SIDES
    }
    providers = {}
    for side in SIDES:
        for unique in (True, False):
            directory = root / f"{side}-{binding(unique)}"
            artifact = _provider(directory, side, unique=unique)
            if artifact["elf_sha256"] == releases[side]["elf_sha256"]:
                raise ValueError(f"{directory}: expected revised provider code")
            providers[side, unique] = {
                "elf": artifact,
                "L0": _compare(root / f"{side}-released", directory, unique),
            }
    release = root / "released"
    _stage(release, root / "left-released", root / "right-released")
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        separate: _observe(frozen, release, Profile(True, True, separate))
        for separate in (False, True)
    }
    rows: dict[str, dict[str, Any]] = {}
    for profile in PROFILES:
        stage = root / f"{binding(profile.left_unique)}-{binding(profile.right_unique)}"
        if not profile.separate:
            _stage(
                stage,
                root / f"left-{binding(profile.left_unique)}",
                root / f"right-{binding(profile.right_unique)}",
            )
        trace = _observe(frozen, stage, profile)
        rows[profile.name] = {
            "baseline": baselines[profile.separate],
            "trace": trace,
            "compatible": trace == baselines[profile.separate],
            "L0": {
                "left": providers["left", profile.left_unique]["L0"],
                "right": providers["right", profile.right_unique]["L0"],
            },
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen unique-template client changed during replay")
    return {
        "glibc": native_glibc_version(),
        "frozen_sha256": digest,
        "client_compiler": client_compiler,
        "provider_compiler": "g++",
        "providers": {
            f"{side}-{binding(unique)}": row
            for (side, unique), row in providers.items()
        },
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.build, client_compiler=args.client_compiler)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
