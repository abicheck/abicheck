# SPDX-License-Identifier: Apache-2.0
"""Judge the checker on every edit of a SYCL device interface.

``python -m abiforge.run.sycl_device_cells OUT [--family NAME,...] [--jobs N]
[--sdk icpx] [--write]``

Each state of ``model/sycl_device_space.py`` becomes one library, and each ordered
pair of a family's states one comparison. Lanes:

* ``binary``: libraries that a C compiler builds from the stated facts, no headers;
* ``headers``: the same libraries with each state's public header, on the cells that
  the libraries alone leave open (:func:`needs_headers`);
* ``sdk`` (with ``--sdk``): DPC++ builds the states. Its own tools must read the
  stated facts back (``run/sycl_device_sdk.py``), and the checker is judged on the
  DPC++ libraries without headers. A state for a vendor's device compiler that the
  package does not have is counted in ``unbuilt``.

:func:`problem` holds a report to the Lean model. A break that the model proves is
absent from an image's own records is counted in ``hidden``, never as covered.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.finding import _RANK, Finding
from abiforge.model.sycl_device_goal import RECEIPT
from abiforge.model.sycl_device_image import c_source
from abiforge.model.sycl_device_predictions import predictions
from abiforge.model.sycl_device_space import FAMILIES, Cell, has_sdk_build, library
from abiforge.model.sycl_device_states import device, host_source
from abiforge.run import sycl_device_sdk

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

DECLARATIONS = Path(__file__).resolve().parents[1] / "fixtures" / "sycl_device_decls"
LANES = ("binary", "headers", "sdk")

#: The least severity for who meets a reason. A client that names the entity
#: breaks; a library whose device entities are private does not.
_FLOORS = {
    "everyone": "BREAKING",
    "device": "COMPATIBLE_WITH_RISK",
    "behavior": "COMPATIBLE_WITH_RISK",
    "packaging": "COMPATIBLE",
}
_REMOVED = frozenset({"SYCL_DEVICE_EXPORT_REMOVED"})
_CONSTANT = frozenset({"SYCL_SPEC_CONSTANT_SIZE_CHANGED"})
_DEFAULT = frozenset({"SYCL_SPEC_CONSTANT_DEFAULT_CHANGED"})
_GLOBAL = frozenset({"SYCL_DEVICE_GLOBAL_SIZE_CHANGED", "VAR_TYPE_CHANGED"})
#: What says each reason in a report made from the libraries alone.
KINDS: dict[tuple[str, str], frozenset[str]] = {
    ("arguments", "argument"): frozenset({"SYCL_KERNEL_ARGUMENT_ABI_CHANGED"}),
    ("names", "kernel_removed"): frozenset({"SYCL_KERNEL_REMOVED"}),
    ("images", "target_removed"): frozenset({"SYCL_IMAGE_TARGET_REMOVED"}),
    ("images", "repackaged"): frozenset({"SYCL_IMAGE_PACKAGING_CHANGED"}),
    ("launch", "argument"): frozenset({"SYCL_KERNEL_ARGUMENT_ABI_CHANGED"}),
    ("launch", "aspect"): frozenset({"SYCL_KERNEL_ASPECT_REQUIRED"}),
    ("launch", "size"): frozenset({"SYCL_KERNEL_LAUNCH_SIZE_REQUIRED"}),
    ("launch", "constant"): _CONSTANT,
    ("constant", "removed"): frozenset({"SYCL_SPEC_CONSTANT_REMOVED"}),
    ("constant", "members"): _CONSTANT | _DEFAULT,
    ("constant", "default"): _DEFAULT,
    ("function", "removed"): _REMOVED,
    ("function", "signature"): frozenset({"SYCL_DEVICE_FUNCTION_ABI_CHANGED"}),
    ("global", "removed"): _REMOVED | {"VAR_REMOVED", "VAR_REMOVED_ELF_ONLY"},
    ("global", "type"): _GLOBAL,
    ("global", "scope"): _GLOBAL | _REMOVED,
}
#: Host facts of the same edit: the function or the global is a host symbol too.
_HOST = {
    "function": frozenset(
        {"FUNC_REMOVED", "FUNC_REMOVED_ELF_ONLY", "FUNC_PARAMS_CHANGED"}
    ),
    "global": frozenset({"SYMBOL_SIZE_CHANGED"}),
}


def hidden(cell: Cell) -> bool:
    """The model proves a break that no image's own records show."""
    answers = predictions().answers(cell)
    return "recorded" not in answers and (
        "argument" in answers and cell.family == "arguments" or "members" in answers
    )


def needs_headers(cell: Cell) -> bool:
    """A library alone hides the break, or shows none: a header must then report
    the one and stay quiet about the other."""
    return hidden(cell) or not predictions().answers(cell).keys() - {"declared"}


def problem(cell: Cell, findings: Iterable[Finding], lane: str) -> str | None:
    """Why the report is wrong for *cell*, or None."""
    answers = predictions().answers(cell)
    evidence = answers.keys() & {"recorded", "declared"}
    reasons = {name: reach for name, reach in answers.items() if reach != "evidence"}
    seen = [f for f in findings if _RANK[f.impact or "BREAKING"] >= _RANK["COMPATIBLE"]]
    allowed = _HOST.get(cell.family, frozenset()) if reasons else frozenset()
    for reason, reach in reasons.items():
        kinds = KINDS[cell.family, reason]
        allowed |= kinds
        if hidden(cell) and reason in ("argument", "members"):
            if lane != "headers":
                continue
            # Only the header shows the edit, in its own kinds.
            kinds = kinds | {f.kind for f in seen}
        elif reason == "members":
            kinds = _CONSTANT
        elif reason == "default" and "recorded" in evidence:
            continue  # the resized constant has no comparable default
        if not any(
            f.kind in kinds and _RANK[f.impact or "BREAKING"] >= _RANK[_FLOORS[reach]]
            for f in seen
        ):
            return f"missed {reason}: {_listed(seen)}"
    if lane == "headers" and (reasons or evidence):
        return None  # the header's own changes are real
    for finding in seen:
        loud = _RANK[finding.impact or "BREAKING"] > _RANK["COMPATIBLE"]
        if not loud or finding.kind in allowed:
            continue
        if lane == "sdk" and not _is_device_fact(finding):
            continue  # the SDK's own host templates differ between the states
        return f"false {finding.describe()} for {sorted(answers)}"
    if "repackaged" in answers and any(
        _RANK[f.impact or "BREAKING"] > _RANK["COMPATIBLE"] for f in seen
    ):
        return f"too severe: {_listed(seen)}"
    return None


def _is_device_fact(finding: Finding) -> bool:
    return finding.kind.startswith("SYCL_") or finding.symbol in ("dg", "dfun")


def _listed(findings: list[Finding]) -> str:
    return "; ".join(sorted({f"{f.kind} [{f.impact}]" for f in findings})) or "nothing"


#: What a device global's host object needs of the SYCL runtime, kept inside the
#: library: DPC++ links a runtime that every state needs alike.
_RUNTIME = """#include <sycl/sycl.hpp>
namespace sycl { inline namespace _V1 { namespace detail {
template <std::size_t Words> handle<Words>::handle() : words{} {}
template <std::size_t Words> handle<Words>::~handle() {}
template struct handle<1>;
static handle<1> state;
}}}
"""


def build_portable(family: str, state: str, directory: Path) -> Path:
    """The state's library from a plain C and C++ compiler."""
    built = directory / "lib.so"
    if built.exists():
        return built
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "api.h").write_text(library(family, state).header)
    (directory / "host.cpp").write_text(host_source(family, state))
    (directory / "runtime.cpp").write_text(_RUNTIME)
    (directory / "device.c").write_text(c_source(device(family, state)))
    for command in (
        ["cc", "-fPIC", "-c", "device.c"],
        ["c++", "-std=c++17", "-fPIC", "-fvisibility-inlines-hidden"]
        + [f"-I{DECLARATIONS}", "-c", "host.cpp"],
        ["c++", "-std=c++17", "-fPIC", "-fvisibility=hidden"]
        + [f"-I{DECLARATIONS}", "-c", "runtime.cpp"],
        ["c++", "-shared", "device.o", "host.o", "runtime.o", "-o", "lib.so"],
    ):
        done = subprocess.run(command, cwd=directory, capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(f"{family} {state}: {done.stderr[:2000]}")
    return built


def read(built: Path, *, headers: bool) -> AbiSnapshot:
    return snapshot(
        built,
        [built.parent / "api.h"] if headers else [],
        version="1",
        is_cxx=True,
        backend="castxml",
        gcc_options="-std=c++17" if headers else None,
        include_roots=[DECLARATIONS] if headers else [],
    )


@dataclass
class Report:
    family: str
    lane: str
    cells: int = 0
    hidden: int = 0
    unbuilt: int = 0
    wrong: dict[str, str] = field(default_factory=dict)

    @property
    def agree(self) -> int:
        return self.cells - self.hidden - self.unbuilt - len(self.wrong)

    def row(self) -> dict[str, int]:
        return {
            "cells": self.cells,
            "agree": self.agree,
            "hidden": self.hidden,
            "unbuilt": self.unbuilt,
        }


def judge(
    family: str,
    lane: str,
    snapshots: Mapping[str, AbiSnapshot],
    states: Collection[str] = (),
) -> Report:
    """Compare every ordered pair of the family's states, or of *states*."""
    report = Report(family, lane)
    # What the checker says about one library on its own is not about the edit.
    standing = {
        state: frozenset(CHECKER.judge(same, same).findings)
        for state, same in snapshots.items()
    }
    for old, new in product(states or FAMILIES[family], repeat=2):
        if old == new:
            continue
        cell = Cell(family, old, new)
        if lane == "headers" and not needs_headers(cell):
            continue
        report.cells += 1
        if old not in snapshots or new not in snapshots:
            report.unbuilt += 1
            continue
        found = [
            finding
            for finding in CHECKER.judge(snapshots[old], snapshots[new]).findings
            if finding not in standing[new]
        ]
        if wrong := problem(cell, found, lane):
            report.wrong[cell.name] = wrong
        elif lane != "headers" and hidden(cell):
            report.hidden += 1
    return report


def run_family(
    family: str, lane: str, out: Path, compiler: str = "", states: Collection[str] = ()
) -> Report:
    snapshots = {}
    contradictions = {}
    for index, state in enumerate(FAMILIES[family]):
        if states and state not in states:
            continue
        if lane == "sdk":
            if not has_sdk_build(family, state):
                continue
            built = sycl_device_sdk.build(
                family, state, out / "sdk" / family / str(index), compiler
            )
            if found := sycl_device_sdk.differences(family, state, built, compiler):
                contradictions[f"{family}:{state}"] = "; ".join(found)
        else:
            built = build_portable(
                family, state, out / "portable" / family / str(index)
            )
        snapshots[state] = read(built, headers=lane == "headers")
    report = judge(family, lane, snapshots, states)
    report.wrong |= contradictions
    return report


def record(reports: Iterable[Report]) -> None:
    rows = json.loads(RECEIPT.read_text()) if RECEIPT.exists() else {}
    for report in reports:
        rows.setdefault(report.family, {})[report.lane] = report.row()
    ordered = {
        family: dict(sorted(rows[family].items()))
        for family in FAMILIES
        if family in rows
    }
    RECEIPT.write_text(json.dumps(ordered, indent=1) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--family", default=",".join(FAMILIES))
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--sdk", default="", help="also judge this compiler's builds")
    parser.add_argument("--lane", default="", help="only these lanes")
    parser.add_argument("--write", action="store_true", help=f"update {RECEIPT.name}")
    args = parser.parse_args(argv)
    lanes = args.lane.split(",") if args.lane else LANES[: 3 if args.sdk else 2]
    chosen = args.family.split(",")
    reports = []
    with ProcessPoolExecutor(args.jobs) as pool:
        # The portable lanes share their libraries: the first one builds them.
        for lane in lanes:
            for report in pool.map(
                run_family,
                chosen,
                [lane] * len(chosen),
                [args.out.resolve()] * len(chosen),
                [args.sdk] * len(chosen),
            ):
                reports.append(report)
                print(report.family, lane, report.row(), f"wrong={len(report.wrong)}")
                for name, text in list(report.wrong.items())[:5]:
                    print(f"  {name}: {text[:600]}", flush=True)
    wrong = sum(len(report.wrong) for report in reports)
    if args.write:
        record(report for report in reports if not report.wrong)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
