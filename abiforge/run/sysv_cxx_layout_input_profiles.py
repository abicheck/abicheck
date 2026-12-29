# SPDX-License-Identifier: Apache-2.0
"""Measure exact C++ layout diagnostics from per-side ELF, headers and DWARF."""

import argparse
import concurrent.futures
import itertools
import json
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers import warm_cli
from abiforge.model.sysv_cxx_virtual_membership import cases
from abiforge.run.sysv_cxx_layout_evidence_audit import (
    _LAYOUT,
    _MEMBERSHIP,
    _PERMUTATIONS,
)
from abiforge.run.two_build_profiles import classify_profiles


@dataclass(frozen=True)
class _Case:
    name: str
    kind: str
    verdict: str
    standard: str
    fixtures: Path
    sides: tuple[str, str, str]

    @property
    def is_cxx(self) -> bool:
        return self.standard.startswith("c++")


def _locate(fixtures: Path, suite: str, route: str = "") -> Path:
    filename = f"layout-{suite}{('-' + route) if route else ''}.json"
    (match,) = (f for f in fixtures.rglob(filename) if not f.parent.is_symlink())
    return match.parent


def _plan(fixtures: Path, c_contracts: Path | None) -> Iterator[_Case]:
    if c_contracts is not None:
        for name, standard in (("c-declaration", "c17"), ("cxx-declaration", "c++17")):
            yield _Case(
                name,
                "type_field_offset_changed",
                "BREAKING",
                standard,
                c_contracts / name,
                ("old", "control", "new"),
            )
    for suite, kind in _PERMUTATIONS.items():
        base = _locate(fixtures, suite, "g++") / suite
        yield _Case(suite, kind, "BREAKING", "c++17", base, ("old", "012", "102"))
    for suite, claims in _LAYOUT.items():
        base = _locate(fixtures, suite, "g++-clang") / (
            "members" if suite == "empty-members" else suite
        )
        for claim in claims:
            released = {
                "empty-members": claim.control.split("-")[0] + "-release",
                "mixed-bases": "shared-release",
            }.get(suite, "release")
            yield _Case(
                claim.name,
                claim.diagnostic,
                claim.verdict,
                "c++17" if suite == "mixed-bases" else "c++20",
                base,
                (released, claim.control, claim.changed),
            )
    base = _locate(fixtures, "virtual-membership") / "memberships"
    lookup = {name: (old, changed) for name, old, changed in cases()}
    for claim in _MEMBERSHIP["virtual-membership"]:
        old_index, new_index = lookup[claim.changed]
        yield _Case(
            claim.name,
            claim.diagnostic,
            claim.verdict,
            "c++17",
            base,
            (f"layout-{old_index}", f"control-{old_index}", f"layout-{new_index}"),
        )
    base = _locate(fixtures, "indirect-membership") / "indirect-membership"
    for claim in _MEMBERSHIP["indirect-membership"]:
        old, changed = claim.changed.split("-to-")
        yield _Case(
            claim.name,
            claim.diagnostic,
            claim.verdict,
            "c++17",
            base,
            (old, f"control-{old}", changed),
        )
    base = _locate(fixtures, "diamond-dispatch") / "diamond"
    yield _Case(
        "cxx-virtual-diamond-dispatch",
        "type_vtable_changed",
        "BREAKING",
        "c++17",
        base,
        (
            "left-alpha-beta-gamma",
            "left-alpha-beta-gamma-control",
            "left-beta-alpha-gamma",
        ),
    )


def _allocated(path: Path) -> dict[str, tuple[int, int, bytes]]:
    with path.open("rb") as stream:
        return {
            section.name: (section["sh_addr"], section["sh_size"], section.data())
            for section in ELFFile(stream).iter_sections()
            if section["sh_flags"] & 2 and section.name != ".note.gnu.build-id"
        }


def _prepare(root: Path, case: _Case, side: str) -> tuple[Path, list[str]]:
    source = case.fixtures / side
    dest = root / case.name / side
    dest.mkdir(parents=True)
    shutil.copyfile(source / "api.h", dest / "api.h")
    unit = "pilot.cpp" if case.is_cxx else "pilot.c"
    shutil.copyfile(source / unit, dest / unit)
    shutil.copyfile(source / "libpilot.so", dest / "elf.so")
    extra = (
        [f"-Wl,--version-script={case.fixtures / 'hide-thunks.map'}"]
        if case.name == "cxx-virtual-diamond-dispatch"
        else []
    )
    cmd = [
        "g++" if case.is_cxx else "gcc",
        f"-std={case.standard}",
        "-O2",
        "-g",
        "-shared",
        "-fPIC",
        *extra,
        unit,
        "-o",
        "debug.so",
    ]
    subprocess.run(cmd, cwd=dest, check=True, timeout=30)
    original, rebuilt = map(_allocated, (dest / "elf.so", dest / "debug.so"))
    difference = sorted(
        key
        for key in original.keys() | rebuilt.keys()
        if original.get(key) != rebuilt.get(key)
    )
    return dest, difference


def _cli(args: list[str], directory: Path) -> int:
    with (directory / "cli.log").open("wb") as trace:
        return subprocess.run(
            warm_cli.command(*args),
            cwd=directory,
            stdout=trace,
            stderr=subprocess.STDOUT,
            timeout=60,
            check=False,
        ).returncode


def _probe(
    root: Path,
    case: _Case,
    inputs: list[tuple[Path, list[str]]],
    role: str,
    flags: tuple[bool, ...],
) -> dict[str, Any]:
    (old_dir, old_diff), control, broken = inputs
    new_dir, new_diff = control if role == "control" else broken
    tag = "".join("1" if flag else "0" for flag in flags)
    directory = root / case.name / "reports" / role / tag
    return _compare_profile(
        directory, case.standard, (old_dir, old_diff), (new_dir, new_diff), flags
    )


def _compare_profile(
    directory: Path,
    standard: str,
    old: tuple[Path, list[str]],
    new: tuple[Path, list[str]],
    flags: tuple[bool, ...],
    *,
    stripped_name: str = "elf.so",
) -> dict[str, Any]:
    old_dir, old_diff = old
    new_dir, new_diff = new
    if len(flags) == 4:
        old_d, old_h, new_d, new_h = flags
        old_b = new_b = False
    else:
        old_d, old_h, old_b, new_d, new_h, new_b = flags
    directory.mkdir(parents=True)
    if (old_d and old_diff) or (new_d and new_diff):
        return {"flags": flags, "status": "unverified-rebuild"}
    args = [
        "compare",
        str(old_dir / ("debug.so" if old_d else stripped_name)),
        str(new_dir / ("debug.so" if new_d else stripped_name)),
        "--depth",
        "build" if old_b or new_b else "headers" if old_h or new_h else "binary",
    ]
    for side, layout, header, build in (
        ("old", old_dir, old_h, old_b),
        ("new", new_dir, new_h, new_b),
    ):
        if header:
            args.extend(("--header", f"{side}={layout / 'api.h'}"))
        if build:
            args.extend(("--build-info", f"{side}={layout / 'compile_commands.json'}"))
    if old_h or new_h or old_b or new_b:
        args.extend(
            (
                "--set",
                f"compile.lang={'c++' if standard.startswith('c++') else 'c'}",
                "--set",
                "compile.frontend=clang",
                "--set",
                f"compile.std={standard}",
            )
        )
    report = directory / "report.json"
    code = _cli([*args, "-o", f"json={report}"], directory)
    if not report.is_file():
        return {"flags": flags, "status": "no-report", "exit": code}
    data = json.loads(report.read_text())
    if not data.get("verdict"):
        return {
            "flags": flags,
            "status": "no-verdict",
            "exit": code,
            "report": str(report),
        }
    findings = [
        {
            key: change.get(key)
            for key in (
                "kind",
                "symbol",
                "description",
                "old_value",
                "new_value",
                "field_name",
            )
        }
        for change in data["changes"]
    ]
    rejected = "evidence_contract_error" in data.get("exit", {}).get("reasons", ())
    return {
        "flags": flags,
        "status": "rejected-evidence-contract" if rejected else "compared",
        "verdict": data["verdict"],
        "findings": findings,
        "exit": code,
        "report": str(report),
    }


def measure(
    fixtures: Path, root: Path, jobs: int, *, c_contracts: Path | None = None
) -> dict[str, Any]:
    axes = ("old.DWARF", "old.headers", "new.DWARF", "new.headers")
    profiles = tuple(itertools.product((False, True), repeat=len(axes)))
    reference = frozenset(("old.headers", "new.headers"))
    matrix: dict[str, Any] = {}
    root.mkdir(parents=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as parallel:
        for case in _plan(fixtures, c_contracts):
            builds = [
                parallel.submit(_prepare, root, case, side) for side in case.sides
            ]
            paths = [build.result() for build in builds]
            work = {
                role: [
                    parallel.submit(_probe, root, case, paths, role, flags)
                    for flags in profiles
                ]
                for role in ("control", "break")
            }
            results = {
                role: [job.result() for job in pending]
                for role, pending in work.items()
            }
            matrix[case.name] = {
                "summary": classify_profiles(
                    axes,
                    results["control"],
                    results["break"],
                    reference,
                    case.kind,
                    case.verdict,
                ),
                "fixture_suite": case.fixtures.name,
                "unmatched_sections": {
                    side: build[1]
                    for side, build in zip(case.sides, paths, strict=True)
                    if build[1]
                },
                "results": results,
            }
    return {"axes": axes, "classes": matrix}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "fixtures", type=Path, help="directory of native layout fixture receipts"
    )
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--c-contracts", type=Path, help="directory of C contract campaign fixtures"
    )
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    stop = warm_cli.start()
    try:
        output = args.output.resolve()
        report = measure(
            args.fixtures.resolve(),
            output,
            args.jobs,
            c_contracts=args.c_contracts.resolve()
            if args.c_contracts is not None
            else None,
        )
        (output / "layout-input-matrix.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    finally:
        stop()


if __name__ == "__main__":
    main()
