# SPDX-License-Identifier: Apache-2.0
"""Replay unchanged TLS clients across shared and isolated glibc namespaces."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.sysv_elf_tls_interposition import MODES, SIDES
from abiforge.model.sysv_elf_tls_namespaces import (
    PROFILES,
    REPRESENTATIVES,
    SCOPES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_elf_tls_interposition import _compare, _provider, _stage

_BRIDGE = """\
extern "C" int* left_tls();
extern "C" int* right_tls();
extern "C" int* bridge_left() { return left_tls(); }
extern "C" int* bridge_right() { return right_tls(); }
"""
_CLIENT = r"""
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <link.h>
#include <thread>

using Accessor = int* (*)();

static void* opened(Lmid_t ns, const char* file) {
    void* handle = dlmopen(ns, file, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        std::fprintf(stderr, "%s\n", dlerror());
        std::exit(3);
    }
    return handle;
}

static Accessor find(void* handle, const char* symbol) {
    auto result = reinterpret_cast<Accessor>(dlsym(handle, symbol));
    if (!result) {
        std::fprintf(stderr, "%s\n", dlerror());
        std::exit(4);
    }
    return result;
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const bool base = !std::strcmp(argv[1], "base");
    const bool shared = !std::strcmp(argv[1], "new-shared");
    const bool isolated = !std::strcmp(argv[1], "new-isolated");
    const bool left_first = !std::strcmp(argv[2], "left");
    if ((!base && !shared && !isolated) ||
        (!left_first && std::strcmp(argv[2], "right"))) return 2;
    void* left;
    void* right;
    if (isolated) {
        if (left_first) {
            left = opened(LM_ID_NEWLM, "./libleft.so");
            right = opened(LM_ID_NEWLM, "./libright.so");
        } else {
            right = opened(LM_ID_NEWLM, "./libright.so");
            left = opened(LM_ID_NEWLM, "./libleft.so");
        }
    } else {
        left = right = opened(base ? LM_ID_BASE : LM_ID_NEWLM, "./bridge.so");
    }

    Lmid_t left_ns, right_ns;
    if (dlinfo(left, RTLD_DI_LMID, &left_ns) ||
        dlinfo(right, RTLD_DI_LMID, &right_ns)) return 5;
    if ((left_ns == LM_ID_BASE) != (right_ns == LM_ID_BASE)) return 5;
    auto left_tls = find(left, isolated ? "left_tls" : "bridge_left");
    auto right_tls = find(right, isolated ? "right_tls" : "bridge_right");
    int* a = left_tls();
    int* b = right_tls();
    const int left_initial = *a;
    const int right_initial = *b;
    *a = 41;
    *b = 59;
    const int left_written = *a;
    const int right_written = *b;
    int worker_same, worker_left, worker_right;
    std::thread worker([&] {
        const int* x = left_tls();
        const int* y = right_tls();
        worker_same = x == y;
        worker_left = *x;
        worker_right = *y;
    });
    worker.join();
    std::printf("%d %d %d %d %d %d %d %d %d %d %d %d\n",
        left_ns == LM_ID_BASE, left_ns == right_ns, a == b,
        left_initial, right_initial, left_written, right_written,
        worker_same, worker_left, worker_right, *a, *b);
}
"""


def _freeze(root: Path) -> Path:
    source = root / "client.cpp"
    executable = root / "frozen-client"
    source.write_text(_CLIENT, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-O2",
            "-std=c++17",
            str(source),
            "-ldl",
            "-pthread",
            "-o",
            str(executable),
        ],
        check=True,
        timeout=30,
    )
    if any(
        name in _readelf(executable, "--dynamic")
        for name in ("libleft.so", "libright.so", "bridge.so")
    ):
        raise ValueError("fixture DSOs must enter through dlmopen")
    return executable


def _bridge(stage: Path, first: str, compiler: str) -> Path:
    (stage / "bridge.cpp").write_text(_BRIDGE, encoding="utf-8")
    second = "right" if first == "left" else "left"
    libraries = [f"lib{side}.so" for side in (first, second)]
    binary = stage / f"bridge-{first}.so"
    subprocess.run(
        [
            compiler,
            "-shared",
            "-fPIC",
            "bridge.cpp",
            "-L.",
            *(f"-l:{lib}" for lib in libraries),
            "-Wl,-rpath,$ORIGIN",
            "-Wl,-z,defs",
            "-o",
            binary.name,
        ],
        cwd=stage,
        check=True,
        timeout=30,
    )
    needed = re.findall(
        r"Shared library: \[(lib(?:left|right)\.so)\]", _readelf(binary, "--dynamic")
    )
    if needed != libraries:
        raise ValueError(f"{binary}: unexpected dependency order {needed}")
    return binary


def _observe(client: Path, stage: Path, profile: Profile) -> tuple[int, ...]:
    result = subprocess.run(
        [client, profile.scope, profile.first],
        cwd=stage,
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        capture_output=True,
        timeout=10,
    )
    expected = " ".join(map(str, profile.trace)) + "\n"
    if result.returncode or result.stderr or result.stdout != expected:
        raise ValueError(f"{profile.name}: expected {expected.strip()}, got {result}")
    return tuple(map(int, result.stdout.split()))


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = {side: root / f"release-{side}" for side in SIDES}
    for side, folder in old.items():
        _provider(folder, side, "default", compiler, release=True)
    released = root / "release"
    _stage(released, old["left"], old["right"])
    bridges = {side: _bridge(released, side, compiler) for side in SIDES}
    client = _freeze(root)
    frozen = {
        p: sha256(p.read_bytes()).hexdigest() for p in (client, *bridges.values())
    }
    baselines = {}
    for first in SIDES:
        stage = root / f"baseline-{first}"
        _stage(stage, old["left"], old["right"])
        (stage / "bridge.so").hardlink_to(bridges[first])
        for scope in SCOPES:
            p = Profile(scope, first, "default", "default")
            baselines[(scope, first)] = _observe(client, stage, p)

    providers = {}
    modes = ("default", "symbolic") if compact else MODES
    for side in SIDES:
        for mode in modes:
            folder = root / f"{side}-{mode}"
            providers[(side, mode)] = {
                "elf": _provider(folder, side, mode, compiler),
                "L0": _compare(old[side], folder, mode),
            }

    rows: dict[str, dict[str, Any]] = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        stage = root / p.name
        stage.parent.mkdir(parents=True, exist_ok=True)
        _stage(stage, root / f"left-{p.left}", root / f"right-{p.right}")
        (stage / "bridge.so").hardlink_to(bridges[p.first])
        trace = _observe(client, stage, p)
        rows[p.name] = {
            "representative": p.representative.name,
            "trace": trace,
            "compatible": trace == baselines[(p.scope, p.first)],
            "L0": {
                "left": providers[("left", p.left)]["L0"],
                "right": providers[("right", p.right)]["L0"],
            },
        }
    for row in rows.values():
        rep = rows[row["representative"]]
        if row != rep:
            raise ValueError(
                f"{row['representative']}: representative lost recorded evidence"
            )
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in frozen.items()
    ):
        raise ValueError("frozen loader client or bridge changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "trace_columns": [
            "base_namespace",
            "same_namespace",
            "main_same_slot",
            "main_left_initial",
            "main_right_initial",
            "main_left_written",
            "main_right_written",
            "worker_same_slot",
            "worker_left_initial",
            "worker_right_initial",
            "main_left_after_join",
            "main_right_after_join",
        ],
        "frozen": {p.name: digest for p, digest in frozen.items()},
        "baselines": {
            f"{scope}/{first}": trace for (scope, first), trace in baselines.items()
        },
        "providers": {f"{side}-{mode}": row for (side, mode), row in providers.items()},
        "representatives": {p.name: p.representative.name for p in PROFILES},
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
