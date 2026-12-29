# SPDX-License-Identifier: Apache-2.0
"""Audit a frozen dynamic loader sequence against ELF TLS provider replacements."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.sysv_elf_tls_dlopen import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import observe_frozen_client
from abiforge.run.sysv_elf_tls_interposition import _compare, _provider, _stage

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>

using GetAddress = int* (*)();

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    bool global = std::strcmp(argv[1], "global") == 0;
    bool early = std::strcmp(argv[1], "early") == 0;
    bool late = std::strcmp(argv[1], "late") == 0;
    if (!global && !early && !late && std::strcmp(argv[1], "local") != 0)
        return 2;

    const char* leading = "./libleft.so";
    void* left = dlopen(leading, RTLD_NOW | (global ? RTLD_GLOBAL : RTLD_LOCAL));
    if (!left) return 3;
    const int promote = RTLD_NOW | RTLD_NOLOAD | RTLD_GLOBAL;
    if (early && dlopen(leading, promote) != left) return 4;
    const bool before = dlsym(RTLD_DEFAULT, "left_tls") != nullptr;
    void* right = dlopen("./libright.so", RTLD_NOW | RTLD_LOCAL);
    if (!right) return 5;
    if (late && dlopen(leading, promote) != left) return 6;
    const bool after = dlsym(RTLD_DEFAULT, "left_tls") != nullptr;

    auto left_get = reinterpret_cast<GetAddress>(dlsym(left, "left_tls"));
    auto right_get = reinterpret_cast<GetAddress>(dlsym(right, "right_tls"));
    if (!left_get || !right_get) return 7;
    int* a = left_get();
    int* b = right_get();
    int orig_a = *a;
    int orig_b = *b;
    *a = 41;
    *b = 59;
    std::printf("%d %d %d %d %d %d %d\n", before, after, a == b,
                orig_a, orig_b, *a, *b);
}
"""


def _freeze(root: Path) -> Path:
    source = root / "frozen.cpp"
    source.write_text(_CLIENT, encoding="utf-8")
    client = root / "frozen"
    subprocess.run(
        ["g++", "-O2", "-std=c++17", source.name, "-ldl", "-o", client.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(client, "--dynamic")
    if "libleft.so" in dynamic or "libright.so" in dynamic:
        raise ValueError(f"{client}: a provider became a startup dependency")
    return client


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    left = root / "left-release"
    right = root / "right-release"
    release = {
        "left": _provider(left, "left", "default", compiler, release=True),
        "right": _provider(right, "right", "default", compiler, release=True),
    }
    work = root / "release"
    _stage(work, left, right)
    frozen = _freeze(root)
    digest = sha256(frozen.read_bytes()).hexdigest()
    schedule = REPRESENTATIVES if compact else PROFILES
    old = {}
    for scope in dict.fromkeys(profile.scope for profile in schedule):
        old[scope] = observe_frozen_client(frozen, work, scope)
        if old[scope] != Profile(scope, False).observed:
            raise ValueError(f"{scope}: unexpected released TLS trace {old[scope]}")

    replacements = {}
    for mode in ("default", "symbolic"):
        provider = root / f"right-{mode}"
        replacements[mode] = {
            "elf": _provider(provider, "right", mode, compiler),
            "L0": _compare(right, provider, mode),
        }
        _stage(root / mode, left, provider)

    cases: dict[str, dict[str, Any]] = {}
    for profile in schedule:
        trace = observe_frozen_client(frozen, root / profile.mode, profile.scope)
        changed = trace != old[profile.scope]
        if trace != profile.observed or changed != profile.changed:
            raise ValueError(
                f"{profile.name}: unexpected replacement TLS trace {trace}"
            )
        cases[profile.name] = {
            "scope": profile.scope,
            "provider": profile.mode,
            "representative": profile.representative.name,
            "release": old[profile.scope],
            "replacement": trace,
            "changed": changed,
            "L0": replacements[profile.mode]["L0"],
        }
    keys = ("release", "replacement", "changed", "L0")
    for name, row in cases.items():
        representative = cases[row["representative"]]
        if any(row[key] != representative[key] for key in keys):
            raise ValueError(f"{name}: representative lost measured evidence")
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen client changed during replay")
    return {
        "frozen_sha256": digest,
        "mode": "compact" if compact else "audit",
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "release": release,
        "replacements": replacements,
        "cases": cases,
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
