# SPDX-License-Identifier: Apache-2.0
"""Shared report checks for stripped C++ SysV witnesses."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Literal

from abiforge.checkers.abicheck_readers import report_has_l2_header_evidence
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.c_contract_evidence import _compare


def compile_frozen_client(
    old: Path,
    name: str,
    source: str,
    *,
    compiler: str = "g++",
    extra_flags: tuple[str, ...] = (),
    link_provider: bool = True,
) -> Path:
    executable = old / name
    unit = executable.with_suffix(".cpp")
    unit.write_text(source, encoding="utf-8")
    subprocess.run(
        [
            compiler,
            "-O2",
            "-std=c++17",
            unit.name,
            *(("./libpilot.so",) if link_provider else ()),
            *extra_flags,
            "-Wl,-z,now",
            "-o",
            executable.name,
        ],
        cwd=old,
        timeout=30,
        check=True,
    )
    return executable


def observe_frozen_client(client: Path, provider: Path, *args: str) -> tuple[int, ...]:
    out = subprocess.check_output([client, *args], cwd=provider, text=True, timeout=10)
    return tuple(map(int, out.split()))


def compare_stripped_cxx(
    old: Path,
    new: Path,
    report_dir: Path,
    *,
    headers: bool,
    expected: int,
    unconfirmed_kinds: tuple[str, ...] = (),
    header_frontend: str = "clang",
    standard: str | None = None,
    config: Path | None = None,
) -> dict[str, Any]:
    path = report_dir / ("l2.json" if headers else "l0.json")
    args: list[str | Path] = [
        "compare",
        old / "libpilot.so",
        new / "libpilot.so",
        "--depth",
        "headers" if headers else "binary",
    ]
    if headers:
        args.extend(
            (
                "--header",
                f"old={old / 'api.h'}",
                "--header",
                f"new={new / 'api.h'}",
                "--set",
                "compile.lang=c++",
                "--set",
                f"compile.frontend={header_frontend}",
            )
        )
        if standard is not None:
            args.extend(("--set", f"compile.std={standard}"))
    if config is not None:
        args.extend(("--config", config))
    # An expected policy exit code can also be returned by an operational
    # error. Never let a report left by an earlier pair stand for this run.
    path.unlink(missing_ok=True)
    _cli(*args, "-o", f"json={path}", expected=expected, expected_report=path)
    report = json.loads(path.read_text())
    if not isinstance(report, dict):
        raise ValueError(f"{path}: expected a JSON report object")
    if headers and not report_has_l2_header_evidence(report):
        raise ValueError(f"{path}: missing stripped ELF and header evidence")
    if not headers:
        if set(report["evidence_tiers"]) != {"elf"}:
            raise ValueError(f"{path}: expected binary-only ELF evidence")
        if expected == 1:
            kinds = {change["kind"] for change in report["changes"]}
            if report["verdict"] != "UNCONFIRMED" or kinds != set(unconfirmed_kinds):
                raise ValueError(f"{path}: unexpected binary-only discrimination")
    return report


def compare_undeclared_additions(
    old: Path, new: Path, exports: set[str], *, declaration: Literal["func", "var"]
) -> dict[str, Any]:
    binary_kind = f"{declaration}_added"
    header_kind = f"{declaration}_added_elf_only"
    l0 = compare_stripped_cxx(
        old,
        new,
        new,
        headers=False,
        expected=1,
        unconfirmed_kinds=(binary_kind, "public_surface_grew") if exports else (),
    )
    l2 = compare_stripped_cxx(old, new, new, headers=True, expected=0)
    expected_l0 = {(binary_kind, symbol) for symbol in exports}
    expected_l2 = {(header_kind, symbol) for symbol in exports}
    if exports:
        expected_l0.add(("public_surface_grew", "<surface>"))
        expected_l2.update(
            {
                ("undocumented_export_ratio_increased", "<surface>"),
                ("unresolved_export_ratio_increased", "<surface>"),
            }
        )
    for level, report, expected, verdict in (
        ("L0", l0, expected_l0, "UNCONFIRMED"),
        ("L2", l2, expected_l2, "COMPATIBLE_WITH_RISK" if exports else "NO_CHANGE"),
    ):
        changes = report["changes"]
        if (
            report["verdict"] != verdict
            or len(changes) != len(expected)
            or {(c["kind"], c["symbol"]) for c in changes} != expected
        ):
            raise ValueError(
                f"{new}/{level}: unexpected {report['verdict']}, {changes}"
            )
    return {
        "L0": {"verdict": l0["verdict"], "diagnostics": l0["changes"]},
        "L2": {"verdict": l2["verdict"], "diagnostics": l2["changes"]},
    }


def compare_unchanged_guard_evidence(old: Path, new: Path) -> dict[str, Any]:
    reports = (
        (
            "L0",
            compare_stripped_cxx(old, new, new, headers=False, expected=1),
            "UNCONFIRMED",
        ),
        (
            "L2",
            compare_stripped_cxx(old, new, new, headers=True, expected=0),
            "NO_CHANGE",
        ),
        (
            "L4+L5",
            _compare(
                new,
                "clang",
                "libpilot.so",
                source=True,
                language="c++",
                operands=(old, new),
            ),
            "NO_CHANGE",
        ),
    )
    levels = {}
    for level, report, expected in reports:
        if report["verdict"] != expected or any(
            level != "L4+L5"
            or change["kind"] != "public_to_internal_dependency"
            or change["operation"] != "unchanged"
            for change in report["changes"]
        ):
            raise ValueError(
                f"{new}/{level}: unexpected report {report['verdict']}, {report['changes']}"
            )
        levels[level] = {"verdict": expected, "diagnostics": report["changes"]}
    return levels
