# SPDX-License-Identifier: Apache-2.0
"""Replay a retained DT_NEEDED version contract with optional later rescue."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_needed_version import (
    PROFILES,
    REPRESENTATIVES,
    SHAPES,
    Profile,
    Shape,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_relocations import RELOCATION_OBSERVER
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_lazy_plt import (
    GUARD,
    STORAGE,
    _build_fallback,
    _consumer,
    _stage,
    _versioned_late,
)
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx

_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

namespace {
RELOCATION_OBSERVER_SOURCE

int owner(const void* value) {
    Dl_info info{};
    if (!value || !dladdr(value, &info) || !info.dli_fname) return -1;
    const char* slash = std::strrchr(info.dli_fname, '/');
    const char* name = slash ? slash + 1 : info.dli_fname;
    if (!std::strcmp(name, "libconsumer.so")) return 0;
    if (!std::strcmp(name, "libfallback.so")) return 1;
    return !std::strcmp(name, "liblate.so") ? 2 : -1;
}
bool load_rescue() {
    return dlopen("./liblate.so", RTLD_NOW | RTLD_GLOBAL) != nullptr;
}
}

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const bool lazy = std::strcmp(argv[1], "lazy") == 0;
    const bool before = std::strcmp(argv[2], "before") == 0;
    const bool after = std::strcmp(argv[2], "after") == 0;
    if (!lazy && std::strcmp(argv[1], "now")) return 2;
    if (!before && !after && std::strcmp(argv[2], "none")) return 2;
    if (before && !load_rescue()) return 3;
    void* consumer = dlopen("./libconsumer.so", (lazy ? RTLD_LAZY : RTLD_NOW) | RTLD_LOCAL);
    if (!consumer) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 5;
    }
    auto cached = reinterpret_cast<int (*)()>(dlsym(consumer, "cached"));
    if (!cached) return 4;
    const void* guard = bound_object(consumer, "GUARD_SYMBOL");
    const void* storage = bound_object(consumer, "STORAGE_SYMBOL");
    if (owner(guard) != 0 || owner(storage) != 0) return 4;
    const auto plt = [&] { return relocation_target(consumer, "guard_seed", R_X86_64_JUMP_SLOT); };
    const void* prior = plt();
    if (after && !load_rescue()) return 3;
    if (prior != plt() || guard != bound_object(consumer, "GUARD_SYMBOL")
        || storage != bound_object(consumer, "STORAGE_SYMBOL")) return 4;
    std::printf("loaded %d\n", owner(prior));
    std::fflush(stdout);
    const int value = cached();
    std::printf("called %d %d\n", value, owner(plt()));
}
"""


def _provider(directory: Path, shape: Shape) -> dict[str, Any]:
    script = directory.parent / f"{shape}.map"
    version = "SEED_1" if shape == "retained" else "SEED_2"
    nodes = "SEED_1 {};\n" if shape == "hole" else ""
    script.write_text(
        nodes + f"{version} {{ global: guard_seed; }};\n", encoding="utf-8"
    )
    value = 17 if shape == "retained" else 73
    return _build(
        directory,
        Source(
            'extern "C" int guard_seed();\n',
            '#include "api.h"\n'
            f"int guard_seed() {{ int volatile value = {value}; return value; }}\n",
            is_cxx=True,
        ),
        extra_flags=("-Wl,-soname,libfallback.so", f"-Wl,--version-script={script}"),
    )


def _audit_provider(path: Path, shape: Shape) -> dict[str, Any]:
    version = "SEED_1" if shape == "retained" else "SEED_2"
    binary = path / "libpilot.so"
    dynamic = _readelf(binary, "--dynamic")
    definition = _readelf(binary, "--version-info")
    symbols = _readelf(binary, "--dyn-syms")
    entries = [
        line.split()[-1] for line in symbols.splitlines() if " guard_seed@" in line
    ]
    if (
        "[libfallback.so]" not in dynamic
        or entries != [f"guard_seed@@{version}"]
        or ("Name: SEED_1" in definition) != (shape != "removed")
    ):
        raise ValueError(
            f"{path}: unexpected named provider, version definition or export"
        )
    return {"seed_exports": entries, "version_definitions": definition}


def _levels(old: Path, new: Path, shape: Shape) -> dict[str, Any]:
    expected = set()
    if shape != "retained":
        expected.update(
            {
                ("symbol_moved_version_node", "guard_seed"),
                ("symbol_version_defined_added", "SEED_2"),
                ("soname_bump_recommended", "DT_SONAME"),
            }
        )
    if shape == "removed":
        expected.add(("symbol_version_node_removed", "SEED_1"))
    levels = {}
    for level, headers in (("L0", False), ("L2", True)):
        code = 4 if expected else (0 if headers else 1)
        verdict = (
            "BREAKING" if expected else ("NO_CHANGE" if headers else "UNCONFIRMED")
        )
        report = compare_stripped_cxx(old, new, new, headers=headers, expected=code)
        changes = report["changes"]
        if (
            report["verdict"] != verdict
            or len(changes) != len(expected)
            or {(c["kind"], c["symbol"]) for c in changes} != expected
        ):
            raise ValueError(
                f"{new}/{level}: unexpected {report['verdict']}, {changes}"
            )
        levels[level] = {"verdict": verdict, "diagnostics": changes}
    return levels


def _freeze(root: Path, compiler: str) -> Path:
    unit, binary = root / "frozen.cpp", root / "frozen"
    unit.write_text(
        _CLIENT.replace("RELOCATION_OBSERVER_SOURCE", RELOCATION_OBSERVER)
        .replace("GUARD_SYMBOL", GUARD)
        .replace("STORAGE_SYMBOL", STORAGE),
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "-O2", "-std=c++17", unit.name, "-ldl", "-o", binary.name],
        cwd=root,
        check=True,
        timeout=30,
    )
    dynamic = _readelf(binary, "--dynamic")
    if any(
        name in dynamic for name in ("libconsumer.so", "libfallback.so", "liblate.so")
    ):
        raise ValueError(f"{binary}: fixture DSOs must enter through dlopen")
    return binary


def observe_needed_loader(frozen: Path, stage: Path, *arguments: str) -> dict[str, Any]:
    env = {**os.environ, "LC_ALL": "C"}
    env.pop("LD_BIND_NOW", None)
    completed = subprocess.run(
        [frozen, *arguments],
        cwd=stage,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    stdout, stderr = completed.stdout.splitlines(), completed.stderr.strip()
    code = completed.returncode
    if (
        code == 5
        and not stdout
        and "libfallback.so" in stderr
        and "SEED_1' not found" in stderr
    ):
        trace = (0, 1, -1, -1, -1)
    elif (
        code == 5
        and not stdout
        and "undefined symbol: guard_seed, version SEED_1" in stderr
    ):
        trace = (0, 2, -1, -1, -1)
    elif (
        code == 127
        and stdout == ["loaded 0"]
        and "undefined symbol: guard_seed, version SEED_1" in stderr
    ):
        trace = (1, 3, -1, -1, 0)
    elif code == 0 and not stderr and len(stdout) == 2:
        loaded, prior = stdout[0].split()
        called, value, owner = stdout[1].split()
        if (loaded, called) != ("loaded", "called"):
            raise ValueError(f"{stage}/{arguments}: unexpected native markers {stdout}")
        trace = (1, 0, int(value), int(owner), int(prior))
    else:
        raise ValueError(
            f"{stage}/{arguments}: unexpected loader outcome {code}: {stdout}, {stderr}"
        )
    return {"trace": trace, "process_status": code, "loader_diagnostic": stderr}


def _observe(frozen: Path, stage: Path, p: Profile) -> dict[str, Any]:
    result = observe_needed_loader(frozen, stage, *p.arguments)
    if result["trace"] != p.trace:
        raise ValueError(f"{p.name}: expected {p.trace}, observed {result}")
    return result


def require_strong_seed_need(consumer_elf: dict[str, Any]) -> None:
    wanted = (
        consumer_elf["version_needs"]
        .partition("File: libfallback.so")[2]
        .partition("File: ")[0]
    )
    if not any(
        "Name: SEED_1 Flags: none " in " ".join(line.split())
        for line in wanted.splitlines()
    ):
        raise ValueError(
            "the retained consumer must have a strong SEED_1 need on libfallback.so"
        )


def replay(
    root: Path, *, client_compiler: str, compact: bool = False
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    released, consumer, late = (
        root / directory for directory in ("release", "consumer", "rescue")
    )
    released_elf = _build_fallback(released, versioned=True)
    consumer_elf = _consumer(consumer, released, versioned=True)
    require_strong_seed_need(consumer_elf)
    rescue_elf = _versioned_late(late, "matching")
    _stage(root / "control", consumer, released, late)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        p.arguments: _observe(frozen, root / "control", p)
        for p in PROFILES
        if p.shape == "retained"
    }
    providers = {}
    for shape in SHAPES:
        directory = root / f"provider-{shape}"
        elf = _provider(directory, shape)
        if (
            elf["header_sha256"] != released_elf["header_sha256"]
            or elf["elf_sha256"] == released_elf["elf_sha256"]
        ):
            raise ValueError(f"{directory}: expected revised ELF and stable header")
        _stage(root / shape, consumer, directory, late)
        providers[shape] = {
            "elf": {**elf, **_audit_provider(directory, shape)},
            **_levels(released, directory, shape),
        }
    rows = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        result = _observe(frozen, root / p.shape, p)
        baseline = baselines[p.arguments]["trace"]
        rows[p.name] = {
            "provider": p.shape,
            "baseline": baseline,
            "compatible": result["trace"] == baseline,
            **result,
        }
    for p in PROFILES:
        if p.name in rows:
            row, representative = rows[p.name], rows[p.representative.name]
            if any(
                row[k] != representative[k]
                for k in ("trace", "compatible", "loader_diagnostic", "process_status")
            ):
                raise ValueError(f"{p.name}: representative lost native evidence")
    if digest != sha256(frozen.read_bytes()).hexdigest():
        raise ValueError("frozen version-need client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "consumer": consumer_elf,
        "release": {**released_elf, **_audit_provider(released, "retained")},
        "rescue": rescue_elf,
        "providers": providers,
        "release_traces": {
            p.name: baselines[p.arguments] for p in PROFILES if p.shape == "retained"
        },
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "trace_columns": [
            "loaded",
            "failure",
            "cached_value",
            "final_plt_owner",
            "prior_plt_owner",
        ],
        "failure_values": {
            "none": 0,
            "version_node_missing": 1,
            "eager_symbol_missing": 2,
            "lazy_symbol_missing": 3,
        },
        "owner_values": {"consumer": 0, "needed_provider": 1, "rescue": 2},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build, client_compiler=args.client_compiler, compact=args.compact
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
