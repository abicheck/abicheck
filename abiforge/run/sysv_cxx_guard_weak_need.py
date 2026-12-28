# SPDX-License-Identifier: Apache-2.0
"""Isolate VER_FLG_WEAK from STB_WEAK on a retained versioned reference."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abicheck.elf_metadata import parse_elf_metadata
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_needed_version import SHAPES
from abiforge.model.sysv_cxx_guard_weak_need import PROFILES, REPRESENTATIVES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_relocations import RELOCATION_OBSERVER
from abiforge.run.sysv_cxx_elf_versions import _readelf, weaken_version_need
from abiforge.run.sysv_cxx_guard_lazy_plt import (
    GUARD,
    STORAGE,
    _build_fallback,
    _stage,
    _versioned_late,
)
from abiforge.run.sysv_cxx_guard_needed_version import (
    _audit_provider,
    _levels,
    _provider,
)
from abiforge.run.sysv_cxx_guard_sharing import _audit

_HEADER = 'extern "C" int cached();\n'
_CLIENT = r"""
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <link.h>

namespace {
RELOCATION_OBSERVER_SOURCE

int owner(const void* value) {
    if (!value) return -1;
    Dl_info info{};
    if (!dladdr(value, &info) || !info.dli_fname) return -2;
    const char* slash = std::strrchr(info.dli_fname, '/');
    const char* name = slash ? slash + 1 : info.dli_fname;
    if (!std::strcmp(name, "libconsumer.so")) return 0;
    if (!std::strcmp(name, "libfallback.so")) return 1;
    return !std::strcmp(name, "liblate.so") ? 2 : -2;
}
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const bool rescue = !std::strcmp(argv[1], "rescue");
    if (!rescue && std::strcmp(argv[1], "none")) return 2;
    if (rescue && !dlopen("./liblate.so", RTLD_NOW | RTLD_GLOBAL)) return 3;
    void* consumer = dlopen("./libconsumer.so", RTLD_LAZY | RTLD_LOCAL);
    if (!consumer) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 5;
    }
    auto cached = reinterpret_cast<int (*)()>(dlsym(consumer, "cached"));
    if (!cached) return 4;
    const void* guard = bound_object(consumer, "GUARD_SYMBOL");
    const void* storage = bound_object(consumer, "STORAGE_SYMBOL");
    if (owner(guard) != 0 || owner(storage) != 0) return 4;
    const void* seed = bound_object(consumer, "guard_seed");
    const int value = cached();
    if (seed != bound_object(consumer, "guard_seed") || cached() != value) return 4;
    std::printf("%d %d\n", value, owner(seed));
}
"""


def _build_consumer(
    directory: Path, fallback: Path, *, weak_import: bool
) -> dict[str, Any]:
    attr = " __attribute__((weak))" if weak_import else ""
    call = "guard_seed ? guard_seed() : 91" if weak_import else "guard_seed()"
    source = f"""#include "api.h"
extern "C" int guard_seed(){attr};
[[gnu::always_inline]] inline int& guarded() {{
    static int value = {call};
    return value;
}}
int cached() {{ return guarded(); }}
"""
    return _build(
        directory,
        Source(_HEADER, source, is_cxx=True),
        extra_flags=(
            "-fno-gnu-unique",
            "-fno-plt",
            "-Wl,-z,lazy",
            "-Wl,-rpath,$ORIGIN",
            "-Wl,--push-state,--no-as-needed",
            str(fallback / "libpilot.so"),
            "-Wl,--pop-state",
        ),
    )


def _audit_consumer(binary: Path, p: Profile) -> dict[str, Any]:
    tag = "guard_seed@SEED_1"
    versions = _readelf(binary, "--version-info")
    needed = versions.partition("File: libfallback.so")[2].partition("File: ")[0]
    flag = "weak" if p.weak_need else "none"
    binding = "WEAK" if p.weak_import else "GLOBAL"
    symbols = [
        line.split()
        for line in _readelf(binary, "--dyn-syms").splitlines()
        if f" {tag} " in line
    ]
    relocs = [
        line.strip()
        for line in _readelf(binary, "--relocs").splitlines()
        if f" {tag} " in line
    ]
    metadata = parse_elf_metadata(binary)
    if (
        len(symbols) != 1
        or symbols[0][4] != binding
        or symbols[0][6] != "UND"
        or len(relocs) != 1
        or "R_X86_64_GLOB_DAT" not in relocs[0]
        or not any(
            f"name: seed_1 flags: {flag} " in " ".join(line.lower().split())
            for line in needed.splitlines()
        )
        or "SEED_1" not in metadata.versions_required.get("libfallback.so", [])
        or (("libfallback.so", "SEED_1") in metadata.strong_version_needs)
        != (not p.weak_need)
    ):
        raise ValueError(
            f"{binary}: expected {binding} import and {flag} version need: {symbols}, {relocs}, {versions}"
        )
    return {
        "elf_sha256": sha256(binary.read_bytes()).hexdigest(),
        "version_needs": versions,
        "strong_seed_need": not p.weak_need,
        "seed_binding": binding,
        "seed_relocation": relocs[0],
        "data_symbols": _audit(binary, "weak", guard=GUARD, storage=STORAGE),
    }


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
        raise ValueError(f"{binary}: fixture DSOs must enter via dlopen")
    return binary


def _observe(client: Path, stage: Path, p: Profile) -> dict[str, Any]:
    env = {**os.environ, "LC_ALL": "C"}
    env.pop("LD_BIND_NOW", None)
    result = subprocess.run(
        [client, "rescue" if p.rescue else "none"],
        cwd=stage,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    diagnostic = result.stderr
    if result.returncode == 0 and not diagnostic:
        value, owner = map(int, result.stdout.split())
        trace = (1, 0, value, owner)
    elif (
        result.returncode == 5
        and not result.stdout
        and "libfallback.so" in diagnostic
        and "SEED_1' not found" in diagnostic
    ):
        trace = (0, 1, -1, -1)
    elif (
        result.returncode == 5
        and not result.stdout
        and "undefined symbol: guard_seed, version SEED_1" in diagnostic
    ):
        trace = (0, 2, -1, -1)
    else:
        raise ValueError(
            f"{p.name}: unexpected loader outcome {result.returncode}: {result.stdout}, {diagnostic}"
        )
    if trace != p.trace:
        raise ValueError(
            f"{p.name}: expected {p.trace}, measured {trace}: {diagnostic}"
        )
    return {
        "trace": trace,
        "process_status": result.returncode,
        "loader_diagnostic": diagnostic,
    }


def replay(
    root: Path, *, client_compiler: str, compact: bool = False
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    released, rescue = root / "released-fallback", root / "rescue"
    released_elf = _build_fallback(released, versioned=True)
    rescue_elf = _versioned_late(rescue, "matching")
    consumers = {}
    for weak_import in (False, True):
        hard = Profile("retained", False, weak_import, False)
        soft = Profile("retained", True, weak_import, False)
        original, patched = root / hard.consumer, root / soft.consumer
        elf = _build_consumer(original, released, weak_import=weak_import)
        patched.mkdir()
        shutil.copyfile(original / "api.h", patched / "api.h")
        mark = weaken_version_need(
            original / "libpilot.so",
            patched / "libpilot.so",
            "libfallback.so",
            "SEED_1",
        )
        consumers[hard.consumer] = {
            **elf,
            **_audit_consumer(original / "libpilot.so", hard),
        }
        consumers[soft.consumer] = {
            **elf,
            **_audit_consumer(patched / "libpilot.so", soft),
            "version_flag_edit": mark,
        }

    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baseline_dir = root / "release"
    baseline_dir.mkdir()
    baselines = {}
    for p in PROFILES:
        if p.shape != "retained":
            continue
        stage = baseline_dir / p.consumer
        if not stage.exists():
            _stage(stage, root / p.consumer, released, rescue)
        baselines[p.name] = _observe(frozen, stage, p)

    providers = {}
    for shape in SHAPES:
        directory = root / f"provider-{shape}"
        elf = _provider(directory, shape)
        if (
            elf["header_sha256"] != released_elf["header_sha256"]
            or elf["elf_sha256"] == released_elf["elf_sha256"]
        ):
            raise ValueError(
                f"{directory}: expected revised ELF and stable public header"
            )
        providers[shape] = {
            "elf": {**elf, **_audit_provider(directory, shape)},
            **_levels(released, directory, shape),
        }

    rows = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        stage = root / p.shape / p.consumer
        if not stage.exists():
            stage.parent.mkdir(exist_ok=True)
            _stage(stage, root / p.consumer, root / f"provider-{p.shape}", rescue)
        result = _observe(frozen, stage, p)
        baseline = baselines[
            Profile("retained", p.weak_need, p.weak_import, p.rescue).name
        ]["trace"]
        rows[p.name] = {
            "provider": p.shape,
            "consumer": p.consumer,
            "baseline": baseline,
            "compatible": result["trace"] == baseline,
            **result,
        }
    for p in PROFILES:
        if p.name in rows:
            row, rep = rows[p.name], rows[p.representative.name]
            if any(
                row[key] != rep[key]
                for key in (
                    "trace",
                    "process_status",
                    "loader_diagnostic",
                    "compatible",
                )
            ):
                raise ValueError(f"{p.name}: representative lost runtime evidence")
    if digest != sha256(frozen.read_bytes()).hexdigest():
        raise ValueError("frozen weak-version client changed during replay")
    for name, elf in consumers.items():
        if (
            elf["elf_sha256"]
            != sha256((root / name / "libpilot.so").read_bytes()).hexdigest()
        ):
            raise ValueError(f"{name}: frozen consumer changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "consumers": consumers,
        "release": {**released_elf, **_audit_provider(released, "retained")},
        "rescue": rescue_elf,
        "providers": providers,
        "release_traces": baselines,
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "trace_columns": ["loaded", "failure", "cached_value", "seed_owner"],
        "failure_values": {
            "none": 0,
            "version_node_missing": 1,
            "strong_symbol_missing": 2,
        },
        "owner_values": {"needed_provider": 1, "rescue": 2, "unresolved": -1},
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
