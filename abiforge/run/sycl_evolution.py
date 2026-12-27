# SPDX-License-Identifier: Apache-2.0
"""Judge every signature edit of a SYCL function against real clients.

``python -m abiforge.run.sycl_evolution OUT [--shape NAME,...] [--jobs N]
[--compiler g++|icpx] [--backend castxml|clang] [--write]``

Each shape of ``model.sycl_evolution`` becomes one old and one new library, and
each cell one namespace in both. Every client of a cell is built twice:

* against the old header and library, then run with the new library;
* from the unchanged source, against the new header and library, then run.

A client reports which argument values arrived. Those two answers must be the
ones that the Lean model gives, and the checker must report what the model says
the worst client meets.

Without ``--backend`` only the clients run. With an SDK compiler (``icpx``) they
use its headers and runtime, and otherwise ``fixtures/sycl_decls``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from abiforge.model.finding import _RANK, Finding
from abiforge.model.sycl_evolution import (
    CLIENT_HEAD,
    SHAPES,
    Cell,
    Client,
    cells,
    header,
    predictions,
    source,
)
from abiforge.run.sycl_host_slots import DECLARATIONS, _run, _runtime_env, _worst

RECEIPT = Path(__file__).resolve().parents[1] / "receipts/sycl_surface/evolution.json"
_STANDARD = "-std=c++17"
_CELL = re.compile(rf"(?:{'|'.join(SHAPES)})_[a-z_]+?_cell")
_ERROR = re.compile(r"^client\.cpp:(\d+):\d+: (?:fatal )?error:", re.M)
#: ``ld.so`` ends a program with this status when it finds no symbol.
_NO_SYMBOL = 127

_MAIN = """#include <unistd.h>
extern "C" int client_entry(bool);
int main(int count, char **) { alarm(20); return client_entry(count == 1); }
"""


def is_sdk(compiler: str) -> bool:
    return Path(compiler).name in ("icpx", "clang++-sycl", "dpcpp")


def command(compiler: str) -> list[str]:
    if is_sdk(compiler):
        return [compiler, "-fsycl", "-fsycl-host-only", "-w", _STANDARD, "-O0"]
    return [compiler, "-w", _STANDARD, "-O0"]


@dataclass(frozen=True)
class Tools:
    """One compiler's commands and the recorder that it built."""

    compiler: str
    directory: Path

    def compile(self, text: Path, *flags: str) -> list[str]:
        return [
            *command(self.compiler),
            "-I",
            str(DECLARATIONS) if not is_sdk(self.compiler) else str(self.directory),
            *flags,
            str(text),
        ]

    def prepare(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        shutil.copy(DECLARATIONS / "evolution.h", self.directory)
        fake = () if is_sdk(self.compiler) else ("-DEVOLUTION_FAKE",)
        runtime = DECLARATIONS / "evolution_runtime.cpp"
        flags = (
            "-shared",
            "-fPIC",
            *fake,
            "-o",
            str(self.directory / "libevolution.so"),
        )
        _run(self.compile(runtime, *flags))
        (self.directory / "main.cpp").write_text(_MAIN)
        main = self.directory / "main.cpp"
        _run(self.compile(main, "-c", "-o", str(self.directory / "main.o")))


def build_library(
    chosen: list[Cell], index: int, directory: Path, tools: Tools
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "api.h").write_text(header(chosen, index))
    (directory / "lib.cpp").write_text(source(chosen, index))
    _run(
        tools.compile(
            directory / "lib.cpp",
            "-shared",
            "-fPIC",
            # Unoptimized code exports the inline functions of the standard headers.
            "-O1",
            "-o",
            str(directory / "libengine.so"),
        )
    )


def compile_clients(
    clients: list[tuple[str, str]], library: Path, output: Path, tools: Tools
) -> set[str]:
    """Compile every client that *library*'s header accepts; return the others."""
    output.mkdir(parents=True, exist_ok=True)
    text = output / "client.cpp"
    head = CLIENT_HEAD.count("\n")
    rejected: set[str] = set()
    # An error can hide a later one, so repeat until the rest compiles.
    for _ in range(4):
        text.write_text(
            CLIENT_HEAD
            + "".join("\n" if name in rejected else source for name, source in clients)
        )
        unlimited = "-ferror-limit=0"
        if Path(tools.compiler).name.startswith("g++"):
            unlimited = "-fmax-errors=0"
        done = subprocess.run(
            [
                *tools.compile(Path("client.cpp"), "-I", str(library), "-c", "-fPIE"),
                "-ffunction-sections",
                "-fdata-sections",
                "-fno-asynchronous-unwind-tables",
                unlimited,
                "-o",
                "client.o",
            ],
            cwd=output,
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        if not done.returncode:
            return rejected
        lines = {int(line) - head - 1 for line in _ERROR.findall(done.stderr)}
        if not lines or min(lines) < 0:
            raise RuntimeError(f"{output}: {done.stderr[-3000:]}")
        rejected |= {clients[line][0] for line in lines}
    raise RuntimeError(f"{output}: the clients still fail: {done.stderr[-2000:]}")


def _link(name: str, objects: Path, library: Path, tools: Tools) -> Path | None:
    """The client alone in a program, or None when a symbol is missing."""
    program = objects / name
    done = subprocess.run(
        [
            tools.compiler,
            *(("-fsycl",) if is_sdk(tools.compiler) else ()),
            str(tools.directory / "main.o"),
            str(objects / "client.o"),
            f"-Wl,--defsym=client_entry={name},--gc-sections,-z,lazy",
            f"-L{library}",
            "-lengine",
            f"-L{tools.directory}",
            "-levolution",
            "-o",
            str(program),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    if not done.returncode:
        return program
    if "undefined reference" in done.stderr or "undefined symbol" in done.stderr:
        return None
    raise RuntimeError(f"{name}: {done.stderr[-2000:]}")


@dataclass(frozen=True)
class Seen:
    """What one client met: the outcome, and the recorder's account of it."""

    outcome: str
    account: str = ""


def _execute(
    program: Path, library: Path, tools: Tools, env: dict[str, str], *, old: bool
) -> Seen:
    paths = [str(library), str(tools.directory), env.get("LD_LIBRARY_PATH", "")]
    done = subprocess.run(
        [str(program), *(() if old else ("new",))],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=60,
        env={**env, "LD_LIBRARY_PATH": os.pathsep.join(filter(None, paths))},
    )
    if done.returncode == 0:
        return Seen("runs")
    if done.returncode == 2:
        return Seen("revalued")
    if done.returncode == _NO_SYMBOL and "symbol" in done.stderr:
        return Seen("unlinked")
    return Seen("garbled", done.stdout.strip() or f"status {done.returncode}")


def observe(
    chosen: list[Cell], directory: Path, tools: Tools
) -> dict[tuple[Cell, str], tuple[Seen, Seen]]:
    """``(built, rebuilt)`` for each ``(cell, form)``; both libraries exist."""
    old, new = directory / "old", directory / "new"
    clients: list[tuple[Cell, Client]] = [
        (cell, client) for cell in chosen for client in cell.clients()
    ]
    sources = [(f"{c.name}_{k.form}", c.client(k)) for c, k in clients]
    if refused := compile_clients(sources, old, directory / "before", tools):
        raise RuntimeError(f"the old header rejects its own clients: {refused}")
    rejected = compile_clients(sources, new, directory / "after", tools)
    env = _runtime_env(tools.compiler)
    seen = {}
    for (cell, client), (name, _) in zip(clients, sources, strict=True):
        before = _link(name, directory / "before", old, tools)
        if before is None:
            raise RuntimeError(f"{name} does not link with the old library")
        control = _execute(before, old, tools, env, old=True)
        if control.outcome != "runs":
            raise RuntimeError(f"{name} fails with the old library: {control}")
        built = _execute(before, new, tools, env, old=True)
        before.unlink()
        rebuilt = Seen("rejected")
        if name not in rejected:
            after = _link(name, directory / "after", new, tools)
            rebuilt = Seen("unlinked")
            if after is not None:
                rebuilt = _execute(after, new, tools, env, old=False)
                rebuilt = Seen(
                    {"runs": "same", "garbled": "altered"}.get(
                        rebuilt.outcome, rebuilt.outcome
                    ),
                    rebuilt.account,
                )
                after.unlink()
        seen[cell, client.form] = built, rebuilt
    return seen


def expected_problem(cell: Cell, findings: list[Finding]) -> str | None:
    """Where the report leaves what the Lean model says of the worst client.

    A report below it hides a break. One above it claims a break that no client of
    the space meets; a warning where nothing breaks is allowed.
    """
    least = predictions().impacts[cell.shape, cell.edit.name]
    impact = _worst(findings)
    kinds = sorted({f"{f.kind}[{f.impact}]" for f in findings})
    if _RANK[impact] < _RANK[least]:
        return f"MISSED {impact} {kinds}, want {least}"
    ceiling = max(least, "COMPATIBLE_WITH_RISK", key=_RANK.__getitem__)
    if _RANK[impact] > _RANK[ceiling]:
        return f"EXCESS {impact} {kinds}, want {least}"
    return None


@dataclass
class Report:
    shape: str
    cells: int = 0
    clients: int = 0
    #: Clients on which the compiler and the program contradict the Lean model.
    refuted: dict[str, str] = field(default_factory=dict)
    problems: dict[str, str] = field(default_factory=dict)
    #: Findings above COMPATIBLE that name no cell.
    strays: list[str] = field(default_factory=list)


#: Risks about the types that a declaration names, not about the edit.
_ADVISORIES = frozenset({"PUBLIC_REACHABILITY_CHANGED"})


def shards(shapes: Iterable[str]) -> list[tuple[str, list[Cell]]]:
    """``(name, cells)`` for each library pair: one for each shape, and one for each
    namespace edit. A moved namespace is a finding about the whole library, so it
    must be the pair's only edit."""
    groups: dict[str, list[Cell]] = {}
    for cell in cells(shapes):
        name = cell.edit.name if cell.edit.old.version else cell.shape
        groups.setdefault(name, []).append(cell)
    return list(groups.items())


def judge_shard(
    shard: tuple[str, list[Cell]],
    out: Path,
    compiler: str = "g++",
    backend: str | None = None,
) -> dict[str, Report]:
    """A report for each shape in the pair."""
    pair, chosen = shard
    directory = out / pair
    tools = Tools(compiler, directory / "tools")
    tools.prepare()
    for index, side in enumerate(("old", "new")):
        build_library(chosen, index, directory / side, tools)
    reports: dict[str, Report] = {}
    for cell in chosen:
        reports.setdefault(cell.shape, Report(cell.shape)).cells += 1
    if backend is None:
        model = predictions().clients
        for (cell, form), seen in observe(chosen, directory, tools).items():
            report = reports[cell.shape]
            report.clients += 1
            claims = model[cell.shape, cell.edit.name, form]
            if claims != (seen[0].outcome, seen[1].outcome):
                report.refuted[f"{cell.name}/{form}"] = f"model {claims}, client {seen}"
        return reports
    from abiforge.checkers.abicheck import CHECKER, snapshot

    sides = []
    for side in ("old", "new"):
        library = directory / side / "libengine.so"
        _run(["strip", str(library)])
        sides.append(
            snapshot(
                library,
                # Not evolution.h too: for two headers abicheck parses each side
                # in both orders, which doubles the cost of a pair.
                [directory / side / "api.h"],
                version=side,
                is_cxx=True,
                backend=backend,
                gcc_options=_STANDARD,
                include_roots=[DECLARATIONS],
            )
        )
    found: dict[str, list[Finding]] = {}
    worst = max(
        (predictions().impacts[c.shape, c.edit.name] for c in chosen),
        key=_RANK.__getitem__,
    )
    for finding in CHECKER.judge(sides[0], sides[1]).findings:
        if finding.symbol.startswith("evolution_"):
            continue  # the recorder, which no library exports
        if (finding.new_value or "").startswith("evolution_"):
            continue  # a body of the recorder's header, which is not the library's
        text = f"{finding.symbol} {finding.qualified_name or ''}"
        if finding.kind == "SYMBOL_RENAMED_BATCH":
            text += finding.old_value or ""
        names = set(_CELL.findall(text))
        for name in names:
            found.setdefault(name, []).append(finding)
        # A finding about the library as a whole: no more than its worst edit.
        allowed = worst if pair not in SHAPES else "COMPATIBLE"
        if finding.kind in _ADVISORIES:
            allowed = max(allowed, "COMPATIBLE_WITH_RISK", key=_RANK.__getitem__)
        if not names and _RANK[finding.impact or "NO_CHANGE"] > _RANK[allowed]:
            reports[chosen[0].shape].strays.append(finding.describe())
    for cell in chosen:
        if problem := expected_problem(cell, found.get(cell.name, [])):
            reports[cell.shape].problems[cell.name] = problem
    return reports


def lane(compiler: str, backend: str | None) -> str:
    return backend or ("sdk" if is_sdk(compiler) else "clients")


def record(name: str, reports: Iterable[Report]) -> None:
    """Replace lane *name*'s rows of the receipt."""
    receipt = json.loads(RECEIPT.read_text()) if RECEIPT.exists() else {}
    for report in reports:
        whole = report.clients or report.cells
        receipt.setdefault(report.shape, {})[name] = {
            "clients" if report.clients else "cells": whole,
            "agree": whole - len(report.refuted) - len(report.problems),
            **({"open": report.problems} if report.problems else {}),
        }
    ordered = {shape: receipt[shape] for shape in SHAPES if shape in receipt}
    RECEIPT.write_text(json.dumps(ordered, indent=1) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--shape", default=",".join(SHAPES))
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--compiler", default="g++")
    parser.add_argument("--backend", choices=("castxml", "clang"))
    parser.add_argument("--write", action="store_true", help=f"update {RECEIPT.name}")
    args = parser.parse_args(argv)
    names = list(dict.fromkeys(args.shape.split(",")))
    if unknown := sorted(set(names) - set(SHAPES)):
        parser.error(f"unknown shapes {unknown}; known: {SHAPES}")
    if shutil.which(args.compiler) is None:
        parser.error(f"{args.compiler} is not on PATH")
    out = args.out.resolve()
    merged = {name: Report(name) for name in names}
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [
            pool.submit(judge_shard, shard, out, args.compiler, args.backend)
            for shard in shards(names)
        ]
        for job in jobs:
            for part in job.result().values():
                report = merged[part.shape]
                report.cells += part.cells
                report.clients += part.clients
                report.refuted |= part.refuted
                report.problems |= part.problems
                report.strays += part.strays
    failed = 0
    for report in merged.values():
        text = json.dumps(asdict(report), indent=1)
        (out / f"{report.shape}.report.json").write_text(text)
        failed += len(report.refuted) + len(report.problems) + len(report.strays)
        print(
            f"{report.shape}: {report.cells} cells, {report.clients} clients, "
            f"{len(report.refuted)} refuted, {len(report.problems)} problems, "
            f"{len(report.strays)} strays"
        )
    if args.write and not failed:
        record(lane(args.compiler, args.backend), merged.values())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
