# SPDX-License-Identifier: Apache-2.0
"""Distinguish a GNU-unique export from its actual resolution by glibc."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_unique_retention import PROFILES, Profile
from abiforge.model.sysv_cxx_unique_static import SYMBOL, binding
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_reports import observe_frozen_client
from abiforge.run.sysv_cxx_unique_static import _compare, audit_counter_binding

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>

constexpr char library[] = "./libpilot.so";
constexpr char symbol[] = "_ZN7CounterILi7EE5valueE";

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    const bool lookup = std::strcmp(argv[1], "lookup") == 0;
    if (!lookup && std::strcmp(argv[1], "load-only") != 0) return 2;
    constexpr int mode = RTLD_NOW | RTLD_LOCAL;
    void* original = dlopen(library, mode);
    if (!original) return 3;
    int before = 0;
    if (lookup) {
        auto value = static_cast<int*>(dlsym(original, symbol));
        if (!value) return 4;
        before = *value;
        *value = 43;
    }
    if (dlclose(original) != 0) return 5;
    void* probe = dlopen(library, mode | RTLD_NOLOAD);
    const bool retained = probe != nullptr;
    if (probe && dlclose(probe) != 0) return 6;

    void* reopened = dlopen(library, mode);
    if (!reopened) return 7;
    const auto value = static_cast<const int*>(dlsym(reopened, symbol));
    if (!value) return 8;
    const int after = *value;
    if (dlclose(reopened) != 0) return 9;
    std::printf("%d %d %d\n", before, retained, after);
}
"""


def _provider(folder: Path, *, unique: bool, release: bool = False) -> dict[str, Any]:
    body = "return 73;" if release else "volatile int value = 73; return value;"
    source = Source(
        "template<int> struct Counter { static inline int value = 17; };\n"
        'extern "C" int marker();\n',
        '#include "api.h"\n'
        "template struct Counter<7>;\n"
        f'extern "C" int marker() {{ {body} }}\n',
        is_cxx=True,
    )
    elf = _build(
        folder,
        source,
        compiler="g++",
        extra_flags=() if unique else ("-fno-gnu-unique",),
    )
    binary = folder / "libpilot.so"
    observed = audit_counter_binding(binary, unique=unique)
    if SYMBOL in _readelf(binary, "--relocs") or "NODELETE" in _readelf(
        binary, "--dynamic"
    ):
        raise ValueError(
            f"{binary}: expected no eager symbol reference or NODELETE flag"
        )
    return {**elf, "binding": observed, "symbol": SYMBOL}


def _freeze(root: Path, compiler: str) -> Path:
    source = root / "frozen.cpp"
    source.write_text(_CLIENT, encoding="utf-8")
    executable = root / "frozen"
    subprocess.run(
        [compiler, "-O2", "-std=c++17", source.name, "-ldl", "-o", executable.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    if "libpilot.so" in _readelf(executable, "--dynamic"):
        raise ValueError(f"{executable}: unexpected startup dependency")
    return executable


def _observe(client: Path, root: Path, profile: Profile) -> tuple[int, ...]:
    trace = observe_frozen_client(client, root, profile.path)
    if trace != profile.trace:
        raise ValueError(
            f"{root}/{profile.path}: observed {trace}, expected {profile.trace}"
        )
    return trace


def replay(root: Path, *, client_compiler: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    release = _provider(old, unique=True, release=True)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        lookup: _observe(frozen, old, Profile(True, lookup)) for lookup in (False, True)
    }
    providers = {}
    for unique in (True, False):
        candidate = root / binding(unique)
        elf = _provider(candidate, unique=unique)
        if elf["elf_sha256"] == release["elf_sha256"]:
            raise ValueError(f"{candidate}: expected revised code")
        providers[binding(unique)] = {
            "elf": elf,
            "L0": _compare(old, candidate, unique),
        }
    rows = {}
    for profile in PROFILES:
        provider = binding(profile.unique)
        trace = _observe(frozen, root / provider, profile)
        rows[profile.name] = {
            "baseline": baselines[profile.lookup],
            "trace": trace,
            "compatible": trace == baselines[profile.lookup],
            "L0": providers[provider]["L0"],
        }
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen client changed during replay")
    return {
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "providers": providers,
        "trace_columns": (
            "before_write_or_zero",
            "resident_after_close",
            "reopened_value",
        ),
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
