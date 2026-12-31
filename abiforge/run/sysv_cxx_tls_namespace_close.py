# SPDX-License-Identifier: Apache-2.0
"""Freeze a C++ client across namespace-local TLS close and reload."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.checkers.sysv_contextual_probes import PROBE_SOURCES
from abiforge.model.sysv_cxx_tls_dlclose import (
    PROFILES as LIFETIMES,
    RELEASED,
    Profile as Lifetime,
)
from abiforge.model.sysv_cxx_tls_namespace_close import (
    PROFILES,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_versions import _readelf
from abiforge.run.sysv_cxx_tls_dlclose import _build_provider, _levels

_CLIENT = (PROBE_SOURCES / "tls-namespace-close.cpp").read_text(encoding="utf-8")


def _freeze(root: Path, released: Path) -> tuple[Path, Path]:
    anchor_source = root / "anchor.c"
    anchor = root / "anchor.so"
    anchor_source.write_text("void anchor(void) {}\n", encoding="utf-8")
    subprocess.run(
        ["gcc", "-shared", "-nostdlib", "-fPIC", str(anchor_source), "-o", str(anchor)],
        check=True,
        timeout=30,
    )
    unit = root / "frozen.cpp"
    client = root / "frozen"
    unit.write_text(_CLIENT, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-O2",
            "-std=c++17",
            "-I",
            str(released),
            str(unit),
            "-pthread",
            "-ldl",
            "-o",
            str(client),
        ],
        check=True,
        timeout=30,
    )
    dynamic = _readelf(client, "--dynamic")
    if (
        "libpilot.so" in dynamic
        or "anchor.so" in dynamic
        or "(NEEDED)" in _readelf(anchor, "--dynamic")
    ):
        raise ValueError(
            "unexpected dependency on a fixture or in the namespace anchor"
        )
    return client, anchor


def _observe(client: Path, candidate: Path, profile: Profile) -> tuple[int, ...]:
    result = subprocess.run(
        [client, profile.scope, profile.name.rsplit("/", 1)[-1]],
        cwd=candidate,
        env={**os.environ, "LC_ALL": "C"},
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode or result.stderr:
        raise ValueError(f"{profile.name}: unexpected loader result {result}")
    values = tuple(map(int, result.stdout.split()))
    if values != profile.trace:
        raise ValueError(f"{profile.name}: observed {values}, expected {profile.trace}")
    return values


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "release"
    released = _build_provider(old, RELEASED, compiler, release=True, reload_probe=True)
    client, anchor = _freeze(root, old)
    frozen = {p: sha256(p.read_bytes()).hexdigest() for p in (client, anchor)}
    (old / "anchor.so").hardlink_to(anchor)
    release = {
        (p.scope, p.runtime_nodelete): _observe(client, old, p)
        for p in PROFILES
        if p.registered and not p.linked_nodelete
    }

    artifacts = {}
    for life in LIFETIMES:
        candidate = root / life.name
        elf = _build_provider(candidate, life, compiler, reload_probe=True)
        if (
            elf["imports"] != released["imports"]
            or elf["elf_sha256"] == released["elf_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected symmetric imports and revised code"
            )
        (candidate / "anchor.so").hardlink_to(anchor)
        artifacts[life] = {"elf": elf, **_levels(old, candidate, life)}

    for linked_nodelete in (False, True):
        clean = artifacts[Lifetime(True, linked_nodelete)]
        hidden = artifacts[Lifetime(False, linked_nodelete)]
        if any(clean[level] != hidden[level] for level in ("L0", "L2", "L4+L5")):
            raise ValueError("static diagnostics changed with hidden TLS registration")

    rows: dict[str, dict[str, Any]] = {}
    for p in REPRESENTATIVES if compact else PROFILES:
        life = Lifetime(p.registered, p.linked_nodelete)
        measured = _observe(client, root / life.name, p)
        rows[p.name] = {
            "representative": p.representative.name,
            "trace": measured,
            "provider": life.name,
            "compatible": measured == release[p.scope, p.runtime_nodelete],
        }
    provider_reports = {life.name: artifact for life, artifact in artifacts.items()}
    for row in rows.values():
        representative = rows[row["representative"]]
        if (
            row["trace"] != representative["trace"]
            or row["compatible"] != representative["compatible"]
            or any(
                provider_reports[row["provider"]][level]
                != provider_reports[representative["provider"]][level]
                for level in ("L0", "L2", "L4+L5")
            )
        ):
            raise ValueError(f"{row['representative']} lost runtime or binary evidence")
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in frozen.items()
    ):
        raise ValueError("frozen launcher or anchor changed during replay")
    return {
        "mode": "compact" if compact else "audit",
        "glibc": native_glibc_version(),
        "frozen": {p.name: digest for p, digest in frozen.items()},
        "trace_columns": (
            "base_namespace",
            "same_libc_registration_address",
            "resident_with_live_worker",
            "events_after_initial_close",
            "events_after_join",
            "resident_at_post_join_probe",
            "events_after_closing_post_join_probe",
            "resident_at_final_probe",
            "armed_cookie_after_reload",
            "events_after_reload_close",
        ),
        "release": released,
        "release_traces": {
            f"{scope}/{int(flag)}": values for (scope, flag), values in release.items()
        },
        "providers": provider_reports,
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
