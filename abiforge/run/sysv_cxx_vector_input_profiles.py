# SPDX-License-Identifier: Apache-2.0
"""Measure exact SysV C++ vector diagnostics using two build artifacts."""

from __future__ import annotations

import argparse
import concurrent.futures
import itertools
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abiforge.checkers import warm_cli
from abiforge.model.sysv_cxx_vector512 import OPTIONS as AVX512
from abiforge.model.sysv_cxx_wide_vector import OPTIONS as AVX
from abiforge.run.sysv_cxx_layout_input_profiles import _allocated, _compare_profile
from abiforge.run.sysv_cxx_vector_evidence_audit import audit
from abiforge.run.two_build_profiles import classify_profiles


@dataclass(frozen=True)
class _BuildPair:
    folder: str
    released: str
    control: str
    replacement: str
    report: str


_PAIRS = (
    _BuildPair("prefix", "avx-0", "avx-0", "avx-1", "avx-padded-to-mixed"),
    _BuildPair(
        "destructor-prefix", "avx-0", "avx-0", "avx-1", "avx-padded-to-destructor"
    ),
    _BuildPair("sret", "avx-0", "avx-0", "avx-1", "avx-direct-to-sret"),
    _BuildPair(
        "target-return", "avx-no-avx", "avx-no-avx", "avx-avx", "avx-no-avx-to-avx"
    ),
    _BuildPair(
        "vector512",
        "avx512f-xmm",
        "avx512f-xmm",
        "avx512f-zmm",
        "avx512f-xmm-to-avx512f-zmm",
    ),
    _BuildPair(
        "vector512",
        "avx512f-ymm",
        "avx512f-ymm",
        "avx512f-zmm",
        "avx512f-ymm-to-avx512f-zmm",
    ),
    _BuildPair(
        "vector512", "avx-xmm", "avx-xmm", "avx512f-xmm", "avx-xmm-to-avx512f-xmm"
    ),
    _BuildPair("wide-vector", "base", "base", "avx", "base-to-avx"),
)
_AXES = tuple(
    f"{side}.{component}"
    for side in ("old", "new")
    for component in ("DWARF", "headers", "build_info")
)
_REFERENCE = frozenset(axis for axis in _AXES if not axis.endswith(".DWARF"))
_FIELDS = ("kind", "symbol", "field_name", "old_value", "new_value", "description")


def _prepare(source: Path, dest: Path) -> tuple[Path, list[str]]:
    dest.mkdir(parents=True)
    for name in ("api.h", "pilot.cpp", "libpilot.so"):
        shutil.copyfile(source / name, dest / name)
    mode = source.name.split("-")[1]
    flags = (AVX512 if source.parent.name == "vector512" else AVX)[mode]
    compiler = ["clang++", "-std=c++17", "-O2", "-shared", "-fPIC", *flags]
    (dest / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(dest),
                    "file": str(dest / "pilot.cpp"),
                    "arguments": [
                        *compiler,
                        "-g0",
                        "-s",
                        "pilot.cpp",
                        "-o",
                        "libpilot.so",
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [*compiler, "-g", "pilot.cpp", "-o", "debug.so"],
        cwd=dest,
        check=True,
        timeout=30,
        capture_output=True,
    )
    # A single recorded compiler invocation is sufficient to select its
    # flags. Keep the implementation out of every compared input profile.
    (dest / "pilot.cpp").unlink()
    original, rebuilt = map(_allocated, (dest / "libpilot.so", dest / "debug.so"))
    return dest, sorted(
        key
        for key in original.keys() | rebuilt.keys()
        if original.get(key) != rebuilt.get(key)
    )


def _matching_diagnostics(
    rows: list[dict[str, Any]], kind: str, symbol: str
) -> list[str]:
    return sorted(
        json.dumps([row.get(field) for field in _FIELDS])
        for row in rows
        if row["kind"] == kind and row["symbol"] == symbol
    )


def _measure_pair(
    fixtures: Path,
    output: Path,
    pair: _BuildPair,
    claims: dict[str, Any],
    parallel: concurrent.futures.Executor,
) -> dict[str, Any]:
    path = (
        f"{pair.report}/option-aware.json"
        if pair.folder == "wide-vector"
        else f"{pair.report}.json"
    )
    (baseline,) = (p for p in fixtures.rglob(path) if pair.folder in p.parts)
    build_root = next(p for p in baseline.parents if p.name == pair.folder)
    old, control, replacement = tuple(
        _prepare(build_root / name, output / name)
        for name in (
            f"old-{pair.released}",
            f"new-{pair.control}",
            f"new-{pair.replacement}",
        )
    )
    work = {
        role: [
            parallel.submit(
                _compare_profile,
                output / role / "".join(str(int(flag)) for flag in flags),
                "c++17",
                old,
                candidate,
                flags,
                stripped_name="libpilot.so",
            )
            for flags in itertools.product((False, True), repeat=len(_AXES))
        ]
        for role, candidate in (("control", control), ("break", replacement))
    }
    rows = {
        role: [future.result() for future in reports] for role, reports in work.items()
    }
    reference = next(
        row
        for row in rows["break"]
        if row["flags"] == tuple(axis in _REFERENCE for axis in _AXES)
    )
    baseline_changes = json.loads(baseline.read_text(encoding="utf-8"))["changes"]
    classes = {}
    kind = (
        "value_abi_trait_changed"
        if pair.folder == "destructor-prefix"
        else "calling_convention_changed"
    )
    for name, claim in claims.items():
        evidence = claim["evidence"]
        if evidence["replacement"]["case"] != pair.report:
            continue
        symbol = evidence["symbol"]
        expected = _matching_diagnostics(baseline_changes, kind, symbol)
        if not expected or expected != _matching_diagnostics(
            reference.get("findings", []), kind, symbol
        ):
            raise ValueError(
                f"{name}: live comparison changed the reference diagnostic"
            )
        classes[name] = classify_profiles(
            _AXES,
            rows["control"],
            rows["break"],
            _REFERENCE,
            kind,
            "BREAKING",
            symbol=symbol,
        )
    return {
        "classes": classes,
        "results": rows,
        "baseline": str(baseline),
        "unmatched_sections": {
            str(path): mismatched
            for path, mismatched in (old, control, replacement)
            if mismatched
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--suite", choices=sorted({pair.folder for pair in _PAIRS}))
    args = parser.parse_args()
    fixtures = args.fixtures.resolve()
    audited = audit(args.inventory, fixtures)
    claims = audited["classes"] | audited["compiler_only"]
    output = args.output.resolve()
    output.mkdir(parents=True)
    results: dict[str, Any] = {}
    stop = warm_cli.start()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as parallel:
            for pair in _PAIRS:
                if args.suite is None or pair.folder == args.suite:
                    results[pair.report] = _measure_pair(
                        fixtures, output / pair.report, pair, claims, parallel
                    )
                    (output / "vector-input-matrix.json").write_text(
                        json.dumps({"axes": _AXES, "suites": results}, indent=2) + "\n",
                        encoding="utf-8",
                    )
    finally:
        stop()


if __name__ == "__main__":
    main()
