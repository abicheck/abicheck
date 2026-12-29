# SPDX-License-Identifier: Apache-2.0
"""Calibrate a secondary destructor effect with unchanged public C++ headers."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from abiforge.model import sysv_cxx_secondary_destructors as destructors
from abiforge.model.finding import Finding
from abiforge.model.l2_checklist import Observation
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_FIXTURE = (
    Path(__file__).resolve().parents[2] / "tests/data/secondary_destructor_thunks"
)


def _build(folder: Path, assembly: str, target: str) -> None:
    folder.mkdir()
    head, separator, tail = assembly.partition("_ZTV1D:\n")
    slots = tail.splitlines(keepends=True)
    if not separator or [line.split() for line in slots[6:8]] != [
        [".quad", name] for name in destructors.SYMBOLS
    ]:
        raise ValueError("missing fixed secondary destructor slot pair")
    slots[6] = f"\t.quad\t{target}\n"
    source = folder / "provider.s"
    source.write_text(head + separator + "".join(slots), encoding="utf-8")
    (folder / "api.h").write_bytes((_FIXTURE / "api.hpp").read_bytes())
    subprocess.run(
        ["g++", "-shared", "-s", source, "-o", folder / "libpilot.so"],
        check=True,
        timeout=30,
    )


def _observe(old: Path, new: Path, backend: str) -> Observation:
    report = compare_stripped_cxx(
        old, new, new, headers=True, expected=0, header_frontend=backend
    )
    return Observation(
        report["verdict"],
        tuple(
            Finding(
                change["kind"].upper(),
                change["symbol"],
                impact=change["compatibility_decision"],
            )
            for change in report["changes"]
        ),
    )


def replay(root: Path, backend: str) -> tuple[Observation, Observation, dict[str, Any]]:
    root.mkdir(parents=True)
    unit = root / "provider.s"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O0",
            "-fPIC",
            "-fvisibility-inlines-hidden",
            "-S",
            _FIXTURE / "provider.cc",
            "-o",
            unit,
        ],
        check=True,
        timeout=30,
    )
    assembly = unit.read_text(encoding="utf-8")
    old, new, control = (root / name for name in ("old", "new", "control"))
    for folder, target in zip(
        (old, new, control),
        (destructors.SYMBOLS[0], destructors.ALTERNATES[0], destructors.EQUIVALENTS[0]),
        strict=True,
    ):
        _build(folder, assembly, target)
    client = compile_frozen_client(
        old,
        "probe",
        (_FIXTURE / "client.cc").read_text(encoding="utf-8"),
        extra_flags=("-I", str(_FIXTURE)),
    )
    observed = {
        folder.name: observe_frozen_client(client, folder)
        for folder in (old, new, control)
    }
    unchanged = destructors.trace((False, False), virtual=False)
    changed = destructors.trace((True, False), virtual=False)
    if observed != {"old": unchanged, "new": changed, "control": unchanged}:
        raise ValueError(f"unexpected destructor observations: {observed}")
    return (
        _observe(old, new, backend),
        _observe(old, control, backend),
        {"trace": observed},
    )
