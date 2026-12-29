# SPDX-License-Identifier: Apache-2.0
"""Compare startup and dlopen when a named ELF version provider becomes unversioned."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_unversioned_need import (
    PROFILES,
    REPRESENTATIVES,
    SHAPES,
    Profile,
    Shape,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_lazy_plt import (
    _consumer,
    _stage,
    _versioned_late,
)
from abiforge.run.sysv_cxx_guard_needed_version import (
    _freeze,
    observe_needed_loader,
    require_strong_seed_need,
)
from abiforge.run.sysv_cxx_reports import compare_stripped_cxx

_STARTUP = r"""
#include <cstdio>
extern "C" int cached();

int main() {
    std::puts("main");
    std::fflush(stdout);
    std::printf("cached %d\n", cached());
}
"""


def _replacement(
    folder: Path, shape: Shape, *, release: bool = False
) -> dict[str, Any]:
    header = 'extern "C" int guard_seed();\n'
    value = "return 17;" if release else "int volatile value = 17; return value;"
    # All providers need a libc version, including the unversioned controls
    # with no DT_VERDEF. Keep DT_VERSYM present even when guard_seed is absent.
    body = (
        "[[gnu::used]] static int private_cookie() { return getpid(); }"
        if shape == "plain-missing"
        else f"int guard_seed() {{ (void)getpid(); {value} }}"
    )
    flags: tuple[str, ...] = ("-Wl,-soname,libfallback.so",)
    if shape in ("retained", "empty-required", "empty-other"):
        node = "SEED_2" if shape == "empty-other" else "SEED_1"
        exports = " global: guard_seed; " if shape == "retained" else ""
        script = folder.parent / f"{shape}.map"
        script.write_text(f"{node} {{{exports}}};\n", encoding="utf-8")
        flags += (f"-Wl,--version-script={script}",)
    return _build(
        folder,
        Source(header, f'#include "api.h"\n#include <unistd.h>\n{body}\n', is_cxx=True),
        extra_flags=flags,
    )


def _audit(folder: Path, shape: Shape) -> dict[str, Any]:
    binary = folder / "libpilot.so"
    dynamic = _readelf(binary, "--dynamic")
    if "[libfallback.so]" not in dynamic:
        raise ValueError(f"{binary}: expected the frozen SONAME")
    if ("(VERDEF)" in dynamic) != (shape not in ("plain", "plain-missing")):
        raise ValueError(f"{binary}: unexpected presence of DT_VERDEF")
    versions = _readelf(binary, "--version-info")
    if "(VERSYM)" not in dynamic or "File: libc.so.6" not in versions:
        raise ValueError(f"{binary}: expected a libc version requirement")
    expected_nodes = (
        {"SEED_1"}
        if shape in ("retained", "empty-required")
        else {"SEED_2"}
        if shape == "empty-other"
        else set()
    )
    seen_nodes = {node for node in ("SEED_1", "SEED_2") if f"Name: {node}" in versions}
    expected_export = (
        ["guard_seed@@SEED_1"]
        if shape == "retained"
        else []
        if shape == "plain-missing"
        else ["guard_seed"]
    )
    exports = [
        fields[-1]
        for line in _readelf(binary, "--dyn-syms").splitlines()
        if (fields := line.split()) and fields[-1].partition("@")[0] == "guard_seed"
    ]
    if exports != expected_export or seen_nodes != expected_nodes:
        raise ValueError(
            f"{binary}: unexpected exports {exports} or version nodes {seen_nodes}"
        )
    return {"seed_exports": exports, "version_definitions": versions}


def _levels(old: Path, new: Path, shape: Shape) -> dict[str, Any]:
    breaking = shape in ("plain", "plain-missing", "empty-other")
    levels = {}
    for level, headers in (("L0", False), ("L2", True)):
        exit_code = 4 if breaking else (0 if headers else 1)
        verdict = (
            "BREAKING" if breaking else ("NO_CHANGE" if headers else "UNCONFIRMED")
        )
        report = compare_stripped_cxx(
            old, new, new, headers=headers, expected=exit_code
        )
        changes = report["changes"]
        expected = (
            {
                ("symbol_version_node_removed", "SEED_1"),
                ("soname_bump_recommended", "DT_SONAME"),
            }
            if breaking
            else set()
        )
        if shape == "plain":
            expected.add(("version_script_missing", "<version-script>"))
        elif shape == "empty-other":
            expected.add(("symbol_version_defined_added", "SEED_2"))
        elif shape == "plain-missing":
            expected.update(
                (
                    ("func_visibility_changed", "guard_seed"),
                    ("public_not_exported", "guard_seed"),
                )
                if headers
                else (
                    ("func_removed_elf_only", "guard_seed"),
                    ("public_surface_shrank", "<surface>"),
                )
            )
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


def _freeze_startup(root: Path, compiler: str, old_stage: Path) -> Path:
    unit, binary = root / "startup.cpp", root / "startup"
    unit.write_text(_STARTUP, encoding="utf-8")
    subprocess.run(
        [
            compiler,
            "-O2",
            "-std=c++17",
            unit.name,
            f"-L{old_stage}",
            "-lconsumer",
            f"-Wl,-rpath-link,{old_stage}",
            "-Wl,-z,lazy",
            "-o",
            binary.name,
        ],
        cwd=root,
        check=True,
        timeout=30,
    )
    if "[libconsumer.so]" not in _readelf(binary, "--dynamic"):
        raise ValueError(
            f"{binary}: expected a startup dependency on the retained consumer"
        )
    return binary


def _startup(client: Path, stage: Path, p: Profile) -> dict[str, Any]:
    env = {**os.environ, "LC_ALL": "C", "LD_LIBRARY_PATH": str(stage)}
    env.pop("LD_BIND_NOW", None)
    result = subprocess.run(
        [client],
        cwd=stage,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    output, diagnostic = result.stdout.splitlines(), result.stderr.strip()
    warning = "libfallback.so: no version information available" in diagnostic
    if result.returncode == 0 and output == ["main", "cached 17"]:
        observed = (1, 0, 17, int(warning))
    elif (
        result.returncode == 127
        and output == ["main"]
        and "undefined symbol: guard_seed, version SEED_1" in diagnostic
    ):
        observed = (1, 3, -1, int(warning))
    elif (
        result.returncode == 1
        and not output
        and "libfallback.so:" in diagnostic
        and "SEED_1' not found" in diagnostic
    ):
        observed = (0, 1, -1, int(warning))
    else:
        raise ValueError(
            f"{stage}: unexpected startup {result.returncode}, {output}, {diagnostic}"
        )
    if observed != p.startup_trace:
        raise ValueError(
            f"{stage}: startup trace {observed}, expected {p.startup_trace}"
        )
    return {
        "trace": observed,
        "process_status": result.returncode,
        "loader_diagnostic": diagnostic,
    }


def _observe(client: Path, stage: Path, p: Profile) -> dict[str, Any]:
    outcome = observe_needed_loader(client, stage, *p.arguments)
    if outcome["trace"] != p.trace:
        raise ValueError(f"{p.name}: observed {outcome}, expected {p.trace}")
    return outcome


def replay(
    root: Path, *, client_compiler: str, compact: bool = False
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    released, consumer, late = (
        root / name for name in ("release", "consumer", "rescue")
    )
    released_elf = _replacement(released, "retained", release=True)
    consumer_elf = _consumer(consumer, released, versioned=True)
    require_strong_seed_need(consumer_elf)
    rescue_elf = _versioned_late(late, "matching")
    _stage(root / "control", consumer, released, late)
    client = _freeze(root, client_compiler)
    startup = _freeze_startup(root, client_compiler, root / "control")
    digests = {
        binary.name: sha256(binary.read_bytes()).hexdigest()
        for binary in (client, startup)
    }
    baselines = {
        p.arguments: _observe(client, root / "control", p)
        for p in PROFILES
        if p.shape == "retained"
    }
    startup_baseline = _startup(
        startup, root / "control", Profile("retained", True, "none")
    )
    providers, startups = {}, {}
    for shape in SHAPES:
        directory = root / f"provider-{shape}"
        elf = _replacement(directory, shape)
        if (
            elf["header_sha256"] != released_elf["header_sha256"]
            or elf["elf_sha256"] == released_elf["elf_sha256"]
        ):
            raise ValueError(f"{directory}: expected revised ELF and stable header")
        _stage(root / shape, consumer, directory, late)
        providers[shape] = {
            "elf": {**elf, **_audit(directory, shape)},
            **_levels(released, directory, shape),
        }
        starts = _startup(startup, root / shape, Profile(shape, True, "none"))
        startups[shape] = {
            **starts,
            "call_compatible": starts["trace"][:3] == startup_baseline["trace"][:3],
        }

    rows = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        outcome = _observe(client, root / p.shape, p)
        baseline = baselines[p.arguments]["trace"]
        rows[p.name] = {
            "provider": p.shape,
            "baseline": baseline,
            "compatible": outcome["trace"] == baseline,
            **outcome,
        }
    for p in PROFILES:
        if p.name not in rows:
            continue
        row, rep = rows[p.name], rows[p.representative.name]
        if any(
            row[k] != rep[k]
            for k in ("trace", "compatible", "loader_diagnostic", "process_status")
        ):
            raise ValueError(f"{p.name}: reduction lost a native observation")
    for binary in (client, startup):
        if sha256(binary.read_bytes()).hexdigest() != digests[binary.name]:
            raise ValueError(f"{binary}: frozen client changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "dlopen_trace_columns": [
            "loaded",
            "failure",
            "cached_value",
            "final_plt_owner",
            "prior_plt_owner",
        ],
        "startup_trace_columns": [
            "entered_main",
            "failure",
            "cached_value",
            "version_warning",
        ],
        "failure_values": {
            "none": 0,
            "version_node_missing": 1,
            "eager_symbol_missing": 2,
            "lazy_symbol_missing": 3,
        },
        "owner_values": {"consumer": 0, "needed_provider": 1, "rescue": 2},
        "client_compiler": client_compiler,
        "frozen_sha256": digests,
        "consumer": consumer_elf,
        "release": {**released_elf, **_audit(released, "retained")},
        "rescue": rescue_elf,
        "providers": providers,
        "startup_release_trace": startup_baseline,
        "startup": startups,
        "release_traces": {
            p.name: baselines[p.arguments] for p in PROFILES if p.shape == "retained"
        },
        "representatives": {p.name: p.representative.name for p in PROFILES},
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
