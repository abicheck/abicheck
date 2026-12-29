# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen client with guard or storage relocation to a third DSO."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_guard_load_timing import (
    PROFILES as TIMING_PROFILES,
    REPRESENTATIVES as TIMING_REPRESENTATIVES,
    Profile as TimingProfile,
)
from abiforge.model.sysv_cxx_guard_sharing import GUARD, STORAGE
from abiforge.model.sysv_cxx_guard_third_scope import PROFILES, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_guard_sharing import _freeze, _provider
from abiforge.run.sysv_cxx_reports import (
    compare_undeclared_additions,
    observe_frozen_client,
)
from abiforge.run.sysv_elf_tls_interposition import _stage

_HEADER = 'extern "C" int third_marker();\n'


def _third_provider(
    directory: Path,
    profile: Profile | TimingProfile,
    *,
    release: bool = False,
    seeded: bool = False,
) -> dict[str, Any]:
    marker = "return 11;" if release else "int volatile value = 11; return value;"
    source = '#include "api.h"\nextern "C" {\n'
    expected = set()
    for name, ctype, selected, value in (
        (GUARD, "unsigned long long", profile.guard_export, int(seeded)),
        (STORAGE, "int", profile.storage_export, 41 if seeded else 0),
    ):
        visibility = "default" if selected else "hidden"
        source += f'[[gnu::used, gnu::visibility("{visibility}")]] {ctype} {name} = {value};\n'
        if selected:
            expected.add(name)
    source += f"int third_marker() {{ {marker} }}\n}}\n"
    artifact = _build(directory, Source(_HEADER, source, is_cxx=True), compiler="g++")
    symbols = {}
    table = _readelf(directory / "libpilot.so", "--dyn-syms")
    for name, size in ((GUARD, "8"), (STORAGE, "4")):
        matches = [
            line.split() for line in table.splitlines() if line.endswith(f" {name}")
        ]
        if name not in expected:
            if matches:
                raise ValueError(f"{directory}: unexpectedly exported {name}")
            continue
        [fields] = matches
        if fields[2:6] != [size, "OBJECT", "GLOBAL", "DEFAULT"] or fields[-2] == "UND":
            raise ValueError(f"{directory}: unexpected third-provider symbol {fields}")
        symbols[name] = "GLOBAL"
    return {**artifact, "symbols": symbols}


def _observe(
    client: Path, stage: Path, profile: Profile | TimingProfile
) -> tuple[int, ...]:
    trace = observe_frozen_client(client, stage, *profile.arguments)
    if trace != profile.trace:
        raise ValueError(
            f"{stage}/{profile.name}: observed {trace}, expected {profile.trace}"
        )
    return trace


def _stage_third(path: Path, left: Path, right: Path, third: Path) -> None:
    _stage(path, left, right)
    (path / "libthird.so").hardlink_to(third / "libpilot.so")


def replay(
    root: Path, *, client_compiler: str, timing: bool = False, compact: bool = False
) -> dict[str, Any]:
    if compact and not timing:
        raise ValueError("compact replay requires the load-timing scenario")
    profiles = TIMING_PROFILES if timing else PROFILES
    root = root.resolve()
    root.mkdir()
    left, right, old = (root / name for name in ("left", "right", "released-third"))
    consumers = {
        "left": _provider(root, left, "left", binding="weak", release=True),
        "right": _provider(root, right, "right", binding="weak", release=True),
    }
    released = _third_provider(old, profiles[0], release=True, seeded=timing)
    _stage_third(root / "release", left, right, old)
    frozen = _freeze(root, client_compiler)
    digest = sha256(frozen.read_bytes()).hexdigest()
    baselines = {
        p.arguments: _observe(frozen, root / "release", p)
        for p in profiles
        if not p.guard_export and not p.storage_export
    }
    providers = {}
    for p in profiles:
        if p.exports in providers:
            continue
        directory = root / f"provider-{p.exports}"
        elf = _third_provider(directory, p, seeded=timing)
        if (
            elf["elf_sha256"] == released["elf_sha256"]
            or elf["header_sha256"] != released["header_sha256"]
        ):
            raise ValueError(f"{directory}: expected revised binary and stable headers")
        _stage_third(root / p.exports, left, right, directory)
        providers[p.exports] = {
            "elf": elf,
            **compare_undeclared_additions(
                old, directory, set(elf["symbols"]), declaration="var"
            ),
        }
    rows = {}
    for p in TIMING_REPRESENTATIVES if compact else profiles:
        trace = _observe(frozen, root / p.exports, p)
        baseline = baselines[p.arguments]
        rows[p.name] = {
            "exports": p.exports,
            "baseline": baseline,
            "trace": trace,
            "compatible": trace == baseline,
        }
    for p in TIMING_PROFILES if timing else ():
        if p.name in rows:
            actual, representative = rows[p.name], rows[p.representative.name]
            if (
                actual["trace"] != representative["trace"]
                or actual["compatible"] != representative["compatible"]
            ):
                raise ValueError(f"{p.name}: representative lost the measured result")
    if sha256(frozen.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen third-provider client changed during replay")
    return {
        "scenario": "load-timing" if timing else "third-scope",
        "mode": "compact" if compact else "audit",
        "release_traces": {
            p.name: baselines[p.arguments]
            for p in profiles
            if not p.guard_export and not p.storage_export
        },
        "representatives": {p.name: p.representative.name for p in TIMING_PROFILES}
        if timing
        else {},
        "glibc": native_glibc_version(),
        "client_compiler": client_compiler,
        "frozen_sha256": digest,
        "consumers": consumers,
        "release": released,
        "providers": providers,
        "trace_columns": [
            "third_globally_visible",
            "loaded_right_first",
            "same_storage",
            "first_result",
            "first_after_second",
            "second_result",
            "first_attempts",
            "second_attempts",
            "first_storage_owner",
            "second_storage_owner",
            "same_guard",
            "first_guard_owner",
            "second_guard_owner",
            *(["preserved_prior_relocations"] if timing else []),
        ],
        "owner_values": {"left": 0, "right": 1, "third": 2},
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--client-compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument(
        "--scenario", choices=("third-scope", "load-timing"), default="third-scope"
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="replay 23 candidate representatives for load-timing",
    )
    args = parser.parse_args()
    if args.compact and args.scenario != "load-timing":
        parser.error("--compact requires --scenario load-timing")
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(
        args.build,
        client_compiler=args.client_compiler,
        timing=args.scenario == "load-timing",
        compact=args.compact,
    )
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
