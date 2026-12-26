"""Measure pairs of edits: one release that makes both at once.

The model is ``abiforge.model.pairs``, the outcomes ``AbiLean.ApiBasis.Pairs``
computes are in ``formal/fixtures/api_pairs.csv``, and ``abiforge.pairs`` joins
them with the receipt this module writes. Usage::

    python -m abiforge.run.api_pairs measure [--alone] [--top N] [--stale]
        [--only NAME[+NAME] ...] [--shard K/N] [--jobs N] [--out FILE] [--update]
        [--verify]
    python -m abiforge.run.api_pairs report

A cell builds the edited library stripped, runs the client built against the old
release on it, compiles the client again, and asks the checker for a report of
the two stripped libraries and their headers, once with each header backend.
"""

from __future__ import annotations

import argparse
import atexit
import shutil
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from abiforge import pairs
from abiforge.model.config import Config, default_config
from abiforge.model.finding import Finding
from abiforge.model.pairs.base import BASE, client
from abiforge.model.pairs.edits import EDITS
from abiforge.model.pairs.release import Release, header, source
from abiforge.model.pairs.shows import hidden
from abiforge.model.seeds import Seed
from abiforge.run.api_goal import LANES, OTHER_DATA_ACCESS
from abiforge.run.exec import RunResult, _compile, _run
from abiforge.run.harness import (
    Built,
    abicheck_judgement,
    build,
    compile_cmd,
)
from abiforge.run.toolchains import build_toolchains

_ROLE = "pc.release"


def seed(release: Release) -> Seed:
    """*release* as the one role of a seed the harness can build."""
    return Seed(
        name="cxx_pairs",
        lang="c++",
        header_template=(
            "#ifndef EDIT_SEED_PC_H",
            "#define EDIT_SEED_PC_H",
            "#pragma GCC visibility push(default)",
            f"@@{_ROLE}@@",
            "#pragma GCC visibility pop",
            "#endif",
        ),
        source_template=('#include "edit_seed.h"', f"@@{_ROLE}@@"),
        roles={
            _ROLE: (header(release), source(release)),
            # The library reads members an edit makes private.
            "build.cflags": ("-fno-access-control -w", ""),
        },
    )


@cache
def lanes() -> tuple[Config, ...]:
    out = []
    for family, backend in LANES:
        of = [t for t in build_toolchains() if t.family == family]
        if not of:
            raise SystemExit(f"no {family} toolchain installed")
        out.append(
            default_config("c++", of[-1]).with_(
                evidence="headers", stripped=True, header_backend=backend
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class Measured:
    backend: str
    old_client: str
    rebuilt: str
    verdict: str
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class _Lane:
    config: Config
    old: Built
    #: Clients of the old release, one per way of reaching a library's object.
    clients: tuple[Path, ...]
    baseline: RunResult


def _build_client(
    config: Config, side: Built, src: Path, exe: Path, pic: bool | None
) -> str:
    """Compile and link *src* against *side*; the compiler's errors, or ``""``."""
    flags = replace(config.flags, pic=pic)
    cmd = compile_cmd(config.producer, config.std, flags, debug=False)
    cmd += ["-w", "-I", str(side.dir), "-o", str(exe), str(src)]
    cmd += ["-L", str(side.dir), "-ledit"]
    done = _compile(cmd, f"client {exe.name}")
    return "" if done.returncode == 0 else done.stderr or "failed"


class Bench:
    """The old side of every lane, built once; ``measure`` adds one new side."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lanes = [self._lane(c) for c in lanes()]

    def _lane(self, config: Config) -> _Lane:
        where = self.root / config.header_backend
        old = build(seed(BASE), config, where / "old")
        src = where / "client.cpp"
        src.write_text(client(), encoding="utf-8")
        exes = []
        own = config.flags.pic
        for i, pic in enumerate((own, OTHER_DATA_ACCESS[config.producer.family])):
            exe = where / f"client-{i}"
            if error := _build_client(config, old, src, exe, pic):
                raise AssertionError(f"the client does not build: {error}")
            exes.append(exe)
        results = {_run(exe, old.dir) for exe in exes for _ in range(2)}
        if len(results) != 1 or next(iter(results)).rc != 0:
            raise AssertionError(f"the client is not stable: {results}")
        return _Lane(config, old, tuple(exes), next(iter(results)))

    def measure(self, release: Release) -> list[Measured]:
        return [self._measure(lane, release) for lane in self.lanes]

    def _measure(self, lane: _Lane, release: Release) -> Measured:
        config = lane.config
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            new = build(seed(release), config, Path(tmp) / "new")
            runs = {_run(exe, new.dir).key() for exe in lane.clients}
            exe = Path(tmp) / "rebuilt"
            src = lane.clients[0].with_name("client.cpp")
            if _build_client(config, new, src, exe, config.flags.pic):
                rebuilt = "rejects"
            else:
                same = _run(exe, new.dir).key() == lane.baseline.key()
                rebuilt = "accepts" if same else "differs"
            answer = abicheck_judgement(lane.old, new)
        return Measured(
            config.header_backend,
            "keeps" if runs == {lane.baseline.key()} else "breaks",
            rebuilt,
            answer.verdict,
            answer.findings,
        )


_BENCH: Bench | None = None


def _bench() -> Bench:
    """This process's bench: its old side serves every cell the process gets."""
    global _BENCH
    if _BENCH is None:
        root = Path(tempfile.mkdtemp(prefix="api-pairs-"))
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        _BENCH = Bench(root)
    return _BENCH


def measure_cell(cell: tuple[str, ...]) -> list[pairs.Row]:
    """The receipt rows of *cell*, one per backend."""
    release = pairs.release_of(cell)
    text = pairs.digest(cell)
    return [
        pairs.Row(
            cell,
            m.backend,
            text,
            m.old_client,
            m.rebuilt,
            m.verdict,
            hidden(cell, m.findings),
        )
        for m in _bench().measure(release)
    ]


def _try_cell(cell: tuple[str, ...]) -> tuple[tuple[str, ...], list[pairs.Row], str]:
    try:
        return cell, measure_cell(cell), ""
    except Exception as error:  # one cell's failure is reported, not the end of a run
        return cell, [], f"{type(error).__name__}: {error}"


def measure(
    cells: Sequence[tuple[str, ...]], jobs: int, out: Path, update: bool
) -> list[str]:
    """Measure *cells* into *out*, saving as it goes; the cells that failed to build."""
    rows = pairs.read_receipt(out) if update else {}
    errors = []
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for i, (cell, found, error) in enumerate(
            pool.map(_try_cell, cells, chunksize=4), 1
        ):
            rows |= {(r.cell, r.backend): r for r in found}
            if error:
                errors.append(f"{'+'.join(cell)}: {error}")
                print(errors[-1], file=sys.stderr, flush=True)
            if i % 200 == 0:
                pairs.write_receipt(rows.values(), out)
                print(f"{i}/{len(cells)}", file=sys.stderr, flush=True)
    pairs.write_receipt(rows.values(), out)
    return errors


def verify(cells: Sequence[tuple[str, ...]], out: Path) -> list[str]:
    """What is wrong with the freshly measured *cells*. An edit alone that this
    run did not measure is read from the checked-in receipt."""
    rows = pairs.read_receipt() | pairs.read_receipt(out)
    found = []
    for cell in cells:
        for backend in pairs.BACKENDS:
            if len(cell) == 2:
                problem = pairs.why_not((cell[0], cell[1]), backend, rows)
            else:
                row = rows.get((cell, backend))
                wrong = row is None or pairs.lean().get(cell) != row.outcome
                problem = "not the outcome Lean computed" if wrong else ""
            if problem:
                found.append(f"{'+'.join(cell)} on {backend}: {problem}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--out", type=Path, default=pairs.RECEIPT)
    m.add_argument("--only", nargs="*", help="NAME or NAME+NAME")
    m.add_argument("--top", type=int, help="the N heaviest cells of the plan")
    m.add_argument("--alone", action="store_true", help="each edit alone, too")
    m.add_argument("--stale", action="store_true", help="what the receipt lacks")
    m.add_argument("--shard", default="0/1")
    m.add_argument("--jobs", type=int, default=1)
    m.add_argument("--update", action="store_true", help="keep OUT's other rows")
    m.add_argument(
        "--verify", action="store_true", help="fail on a cell that does not pass"
    )
    sub.add_parser("report")
    args = parser.parse_args(argv)
    if args.cmd == "report":
        print(pairs.report())
        return 0
    cells: list[tuple[str, ...]]
    if args.only:
        cells = [tuple(name.split("+")) for name in args.only]
    else:
        cells = [(e.name,) for e in EDITS] if args.alone else []
        cells += pairs.plan()[: args.top]
    if args.stale:
        rows = pairs.read_receipt(args.out)
        cells = [
            c
            for c in cells
            if any(
                (c, b) not in rows or rows[c, b].digest != pairs.digest(c)
                for b in pairs.BACKENDS
            )
        ]
    k, n = map(int, args.shard.split("/"))
    errors = measure(cells[k::n], args.jobs, args.out, args.update or args.stale)
    print(f"{len(cells[k::n])} cells, {len(errors)} did not build", file=sys.stderr)
    problems = verify(cells[k::n], args.out) if args.verify else []
    print("\n".join(problems), file=sys.stderr)
    return 1 if errors or problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
