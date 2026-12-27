# SPDX-License-Identifier: Apache-2.0
"""Run the twelve builds that cover five families of compiler options.

The compiler, the linker and a separate client are witnesses. A witness that
disagrees with the model stops the run. A checker answer that disagrees is
written down for its row, and the run then ends with a nonzero status.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import astuple
from functools import cache, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.build_options import (
    BASELINE,
    FAMILIES,
    IMPACT,
    Build,
    Note,
    breaks,
    domain,
    header_domain,
    notes,
    schedule,
)
from abiforge.run.build_options_fixture import (
    HEADER,
    LIBRARY,
    Toolchain,
    build_library,
    prepare,
    probe_layout,
    write_database,
)
from abiforge.run.l2_mechanisms import _receipt
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot
    from abiforge.checkers.protocol import Judgement
    from abiforge.model.finding import Finding

_BREAK = {"BREAKING", "API_BREAK"}
_OPTION = ("build-option:", "link-option:")


def _scan(
    folder: Path,
    tools: Toolchain,
    side: str,
    *,
    database: Path | None = None,
    headers: bool = True,
) -> AbiSnapshot:
    # The checker gets a release directory without the source or the database,
    # so only an explicit database can carry build data.
    with tempfile.TemporaryDirectory() as release:
        library = Path(release) / LIBRARY
        shutil.copyfile(folder / LIBRARY, library)
        header = Path(release) / "api.hpp"
        header.write_text(HEADER, encoding="utf-8")
        snap = snapshot(
            library,
            [header] if headers else [],
            version=side,
            is_cxx=True,
            backend="clang",
            gcc_options="-std=c++17" if headers else None,
            compiler=tools.driver,
            public_dump=True,
            build_info=database,
        )
    verify_release_evidence(snap, "clang" if headers else None)
    return snap


def _names(finding: Finding, note: Note, family: str, *, reverse: bool) -> bool:
    """Whether *finding* is about the option that *note* asks for."""
    released, build = finding.old_value, finding.new_value
    if reverse:
        released, build = build, released
    # ``-mtune`` names a processor too, but it does not choose one.
    if released or ("tune" in finding.symbol and family != "codegen"):
        return False
    # Several values are reported as a list, and each of them must be the option's.
    texts = [f"{finding.symbol} {v}".lower() for v in (build or "").split(", ")]
    marks = "|".join(map(re.escape, note.marks))
    whole = re.compile(rf"(?<![\w.+-])(?:{marks})(?![\w.+-])")
    return finding.symbol.startswith(note.symbol) and all(map(whole.search, texts))


def option_problems(
    build: Build, result: Judgement, *, reverse: bool = False
) -> list[str]:
    """What is missing from, or wrong in, the findings about build options.

    Every changed family must have its finding, and every finding a family. So a
    checker that reports an option the build does not use is wrong as well.
    """
    found = [f for f in result.findings if f.symbol.startswith(_OPTION)]
    problems = []
    due: list[Finding] = []
    for family, note in notes(build).items():
        named = [f for f in found if _names(f, note, family, reverse=reverse)]
        due += named
        label = f"{family}={build.values[family]}"
        if not named:
            problems.append(f"{label}: no {note.symbol} finding names it")
        elif any((f.kind, f.impact) != (note.kind, IMPACT[note.kind]) for f in named):
            seen = sorted({f"{f.kind} ({f.impact})" for f in named})
            problems.append(f"{label}: expected {note.kind}, saw {', '.join(seen)}")
    extra = sorted(f"{f.symbol} ({f.new_value})" for f in found if f not in due)
    if extra:
        problems.append(f"reports a setting that is not in effect: {extra}")
    return problems


def layout_problems(old: Build, new: Build, result: Judgement) -> list[str]:
    """Compare the answer about ``Packet`` with the measured layouts."""
    if old.layout == new.layout:
        return unchanged_problems(result)
    problems = []
    if result.verdict != "BREAKING":
        problems.append(f"layout changed, verdict {result.verdict}")
    before, after = old.layout, new.layout
    for kind, a, b in (
        ("TYPE_SIZE_CHANGED", before.size, after.size),
        ("TYPE_ALIGNMENT_CHANGED", before.align, after.align),
    ):
        want = (kind, "Packet", "BREAKING", str(a * 8), str(b * 8))
        if a != b and not any(
            (f.kind, f.symbol, f.impact, f.old_value, f.new_value) == want
            for f in result.findings
        ):
            saw = [
                f"{f.old_value} -> {f.new_value}"
                for f in result.findings
                if (f.kind, f.symbol) == (kind, "Packet")
            ]
            problems.append(f"Packet {kind} {a * 8} -> {b * 8} bits, saw {saw}")
    return problems


def unchanged_problems(result: Judgement) -> list[str]:
    """A build with the released layout must not be called a break."""
    if result.verdict in _BREAK or any(f.impact in _BREAK for f in result.findings):
        return [f"layout is unchanged, verdict {result.verdict}"]
    return []


def _refusal(result: Judgement) -> list[str]:
    if result.verdict == "REFUSED":
        return [f"refused to compare: {sorted(result.kinds)}"]
    return []


def _crash(exc: Exception) -> dict[str, Any]:
    """A checker that stops with an error gave no answer for this row."""
    text = f"checker failed: {type(exc).__name__}: {exc}"
    return {"verdict": "ERROR", "problems": [text]}


@cache
def _released(root: Path, tools: Toolchain, mode: str) -> AbiSnapshot:
    folder = root / "released"
    database = None if mode == "headers" else folder / "compile_commands.json"
    return _scan(folder, tools, "old", database=database, headers=mode != "options")


def measure(root: Path, tools: Toolchain, build: Build) -> dict[str, Any]:
    """Build one row, then ask the checker both ways at both evidence levels."""
    folder = root / build.name
    row: dict[str, Any] = {
        "options": build.values,
        "tokens": list(build.tokens),
        "layout_changed": breaks(build),
        "witness": build_library(folder, tools, build),
        "answers": {},
    }
    for mode in ("build-data", "headers"):
        database = folder / "compile_commands.json" if mode == "build-data" else None
        try:
            old = _released(root, tools, mode)
            new = _scan(folder, tools, "new", database=database)
        except Exception as exc:
            row["answers"].update(
                {f"{mode}/{way}": _crash(exc) for way in ("forward", "reversed")}
            )
            continue
        for direction, pair, sides in (
            ("forward", (old, new), (BASELINE, build)),
            ("reversed", (new, old), (build, BASELINE)),
        ):
            name = f"{mode}/{direction}"
            try:
                result = CHECKER.judge(*pair)
            except Exception as exc:
                row["answers"][name] = _crash(exc)
                continue
            problems = _refusal(result)
            if mode == "build-data":
                problems += layout_problems(*sides, result)
                problems += option_problems(
                    build, result, reverse=direction == "reversed"
                )
            elif not breaks(build):
                problems += unchanged_problems(result)
            row["answers"][name] = {**_receipt(result), "problems": problems}
    return row


def _option_findings(result: Judgement) -> frozenset[tuple[str | None, ...]]:
    return frozenset(
        (f.kind, f.symbol, f.impact, f.old_value, f.new_value)
        for f in result.findings
        if f.symbol.startswith(_OPTION)
    )


def replay_options(
    root: Path, tools: Toolchain, build: Build
) -> tuple[Build, frozenset[tuple[str | None, ...]], list[str]]:
    """Ask about the command alone: released library, no header, new database."""
    released = root / "released"
    try:
        with tempfile.TemporaryDirectory() as folder:
            database = write_database(Path(folder), tools, build)
            new = _scan(released, tools, "new", database=database, headers=False)
        result = CHECKER.judge(_released(root, tools, "options"), new)
    except Exception as exc:
        return build, frozenset(), _crash(exc)["problems"]
    problems = [
        *_refusal(result),
        *unchanged_problems(result),
        *option_problems(build, result),
    ]
    return build, _option_findings(result), problems


def summarize_replay(
    rows: Iterable[tuple[Build, frozenset[tuple[str | None, ...]], list[str]]],
) -> dict[str, Any]:
    """Count problems, and test that the families do not affect each other.

    The findings of a build must be the findings of its five values, each
    taken alone. That is what lets one row stand for every row with a value.
    """
    seen = {build: (found, problems) for build, found, problems in rows}
    problems: Counter[str] = Counter()
    mixed = []
    for build, (found, wrong) in seen.items():
        problems.update(wrong)
        alone = [
            seen[Build(**{family: value})][0] for family, value in build.values.items()
        ]
        if found != frozenset().union(*alone):
            mixed.append(build.name)
    return {
        "rows": len(seen),
        "rows_with_problems": sum(bool(wrong) for _, wrong in seen.values()),
        "problems": dict(sorted(problems.items())),
        "rows_where_families_interact": len(mixed),
        "first_interactions": mixed[:20],
    }


def _probe(root: Path, driver: str, build: Build) -> list[int]:
    layout = probe_layout(root / "probe" / build.name, driver, build)
    if layout != build.layout:
        raise ValueError(f"{build.name}: measured {layout}, expected {build.layout}")
    return list(astuple(layout))


def audit(work: Path, cc: str, *, full: bool = False, jobs: int = 4) -> dict[str, Any]:
    driver = shutil.which(cc)
    if not driver or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires native Linux x86-64 and the Intel compiler")
    if "avx512f" not in Path("/proc/cpuinfo").read_text(encoding="utf-8").split():
        raise ValueError("requires a processor that can load AVX-512 code")
    version = run([driver, "--version"], work).stdout.splitlines()[0]
    if "Intel" not in version:
        raise ValueError(f"requires the Intel compiler, got {version}")
    tools = prepare(work, driver)
    released = build_library(work / "released", tools, BASELINE)
    plan = schedule()
    report: dict[str, Any] = {
        "compiler": version,
        "openmp_stand_in": tools.openmp_stand_in is not None,
        "full": full,
        "domain": sum(1 for _ in domain()),
        "released": released,
    }
    with ProcessPoolExecutor(jobs) as pool:

        def every(task: Callable[..., Any], builds: Iterable[Build]) -> list[Any]:
            return list(pool.map(task, builds, chunksize=1))

        report["rows"] = every(partial(measure, work, tools), plan)
        if full:
            layouts = every(partial(_probe, work, driver), header_domain())
            report["header_builds"] = len(layouts)
            report["header_layouts"] = len({tuple(numbers) for numbers in layouts})
            replay = pool.map(
                partial(replay_options, work, tools), domain(), chunksize=60
            )
            report["option_replay"] = summarize_replay(replay)
    report["summary"] = summarize(report)
    return report


def _outcome(changed: bool, verdict: str) -> str:
    if verdict in {"ERROR", "REFUSED"}:
        return "no answer"
    if verdict in _BREAK:
        return "break found" if changed else "false break"
    return "break missed" if changed else "clean"


def summarize(report: dict[str, Any]) -> dict[str, Any]:
    """Recompute the coverage and the counts from the rows of a receipt."""
    rows = report["rows"]
    if [r["options"] for r in rows] != [b.values for b in schedule()]:
        raise ValueError("the receipt does not hold the scheduled rows")
    for row, build in zip(rows, schedule(), strict=True):
        if tuple(row["witness"]["layout"]) != astuple(build.layout):
            raise ValueError(f"{build.name}: wrong layout in the receipt")
    answers: dict[str, Counter[str]] = {}
    for row in rows:
        for name, answer in row["answers"].items():
            answers.setdefault(name, Counter())[
                _outcome(row["layout_changed"], answer["verdict"])
            ] += 1
    # None: the replay belongs to --full and was not run.
    replay = report.get("option_replay", {})
    interacting = replay.get("rows_where_families_interact")
    return {
        "builds": len(rows),
        "layouts": len({tuple(r["witness"]["layout"]) for r in rows}),
        "values": {
            family: len({r["options"][family] for r in rows}) for family in FAMILIES
        },
        "answers": {name: dict(count) for name, count in answers.items()},
        "rows_with_problems": sum(
            any(a["problems"] for a in r["answers"].values()) for r in rows
        ),
        "replay_rows_with_problems": replay.get("rows_with_problems"),
        "replay_rows_where_families_interact": interacting,
    }


def failed(summary: dict[str, Any]) -> bool:
    return any(
        summary[key]
        for key in (
            "rows_with_problems",
            "replay_rows_with_problems",
            "replay_rows_where_families_interact",
        )
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="icpx")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        report = audit(Path(folder), args.cc, full=args.full, jobs=args.jobs)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    for row in report["rows"]:
        for name, answer in row["answers"].items():
            for problem in answer["problems"]:
                print("-".join(row["options"].values()), f"[{name}]", problem)
    for problem, count in report.get("option_replay", {}).get("problems", {}).items():
        print(f"[option replay, {count} rows]", problem)
    print(json.dumps(report["summary"], indent=2))
    return int(failed(report["summary"]))


if __name__ == "__main__":
    raise SystemExit(main())
