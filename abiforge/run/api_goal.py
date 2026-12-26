"""Measure the API goal: every edit class generated, proved and checked.

The goal (``docs/contribute/plans/abiforge-language-goal.md``) is a matrix.
Its rows are the edit classes of ``abiforge.model.edit_model``; its columns:

* ``generator``: an operator declares the class;
* ``lean``: ``formal/fixtures/api_basis.csv`` has a computed row for it;
* ``checker``: the row's operator passes at the primary ``{B,H}`` evidence
  with both header backends, and the compiler measures what Lean computed.

``measure`` runs the cells and writes the receipt ``abiforge.goal``
reads. Usage::

    python -m abiforge.run.api_goal measure OUT.json [--family methods]
        [--only NAME ...] [--shard K/N] [--jobs N] [--update]
    python -m abiforge.run.api_goal report
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

from abiforge import goal
from abiforge.model.config import STANDARDS, Config, Consumer, default_config
from abiforge.model.seeds import SEED_BY_NAME, Seed
from abiforge.operators import EditOp
from abiforge.run.cells import CellContext, CellResult, run_cell
from abiforge.run.exec import _compile, _run
from abiforge.run.harness import Built, compile_cmd
from abiforge.run.toolchains import build_toolchains

#: The two ways a cell reads headers, each with its own producer.
LANES = (("gcc", "castxml"), ("clang", "clang"))
#: gcc's executables copy a library's object into themselves and clang's reach
#: it in the library. Each lane also runs the clients built the other way.
OTHER_DATA_ACCESS = {"gcc": True, "clang": False}
#: Edits per work item: enough to share an old side, few enough to spread.
BATCH = 8


def configs(op: EditOp, seed: Seed) -> list[Config]:
    """The stripped-headers configuration of *op*, one per lane."""
    out = []
    for family, backend in LANES:
        of = [t for t in build_toolchains() if t.family == family]
        if not of:
            raise SystemExit(f"no {family} toolchain installed")
        config = default_config(seed.lang, of[-1]).with_(
            evidence="headers", stripped=True, header_backend=backend
        )
        if not op.standard_ok(config.std):
            config = config.with_(
                std=next(
                    s for s in STANDARDS if s.lang == seed.lang and op.standard_ok(s)
                )
            )
        other = replace(config.flags, pic=OTHER_DATA_ACCESS[family])
        out.append(config.with_(consumers=(Consumer(), Consumer(flags=other))))
    return out


def rebuilt_outcome(
    ctx: CellContext, seed: Seed, config: Config, old: Built, new: Built, tag: str
) -> str:
    """What each client source does against the new header *and* library."""
    consumer = config.consumer_set[0]
    clients, _ = ctx.oracle._old(seed, config, old, consumer)
    outcome = "accepts"
    for shape, exe in clients.exes.items():
        src = exe.with_suffix(".cpp" if seed.lang == "c++" else ".c")
        out = exe.parent / f"{shape}-{tag}"
        cmd = compile_cmd(consumer.toolchain, consumer.std, consumer.flags, debug=False)
        cmd += ["-w", "-I", str(new.dir), "-o", str(out), str(src)]
        cmd += ["-L", str(new.dir), "-ledit"]
        if _compile(cmd, f"rebuilt client {shape}").returncode != 0:
            return "rejects"
        if _run(out, new.dir).key() != clients.baseline[shape].key():
            outcome = "differs"
    return outcome


def shown_by_rebuild(op: EditOp, config: Config, rebuilt: str) -> bool:
    """Whether the rebuilt clients show the effect *op* must report.

    The oracle runs old programs and checks syntax. A rebuilt client that no
    longer links, or that prints another value, shows a source break too.
    """
    return op.expect(config).verdict_min == "API_BREAK" and rebuilt != "accepts"


def measure_cell(
    ctx: CellContext, op: EditOp, seed: Seed, config: Config
) -> dict[str, str]:
    """One receipt row: the reconciled cell and the two measured outcomes."""
    result: CellResult = run_cell(op, seed, config, ctx)
    row = {
        "edit": op.name,
        "digest": goal.digest(op),
        "seed": seed.name,
        "backend": config.header_backend,
        "std": config.std.name,
        "cell": result.cls,
        "verdict": result.verdict,
        "kinds": " ".join(sorted(result.kinds)),
        "detail": result.reason
        or "; ".join(result.reconciled.problems if result.reconciled else ()),
    }
    truth = result.exec_truth
    if truth is not None and truth.available:
        row["old_client"] = "breaks" if truth.binary_break else "keeps"
        old = ctx.cache.get(seed, config)
        new = ctx.new_cache.get(op, seed, config)
        row["rebuilt"] = rebuilt_outcome(ctx, seed, config, old, new, op.name)
        if row["cell"] == "non-observable" and shown_by_rebuild(
            op, config, row["rebuilt"]
        ):
            row["cell"], row["detail"] = "agree", ""
        row["signals"] = "; ".join(truth.signals)[:300]
    return row


def measure_seed(seed_name: str, names: tuple[str, ...]) -> list[dict[str, str]]:
    """Every named edit of one seed; the old side is built once per lane."""
    seed = SEED_BY_NAME[seed_name]
    rows = []
    with tempfile.TemporaryDirectory(prefix="api-goal-") as tmp:
        ctx = CellContext.at(Path(tmp))
        for name in names:
            op = goal.operator(name)
            for config in configs(op, seed):
                row = measure_cell(ctx, op, seed, config)
                rows.append(row)
                flag = "" if goal.agrees(row) else "   <-- " + goal.why_not(row)
                print(
                    f"{row['cell']:16} {row['backend']:8} {name}: {row['verdict']} "
                    f"{row.get('old_client')}/{row.get('rebuilt')} "
                    f"[{row['kinds']}]{flag}",
                    file=sys.stderr,
                    flush=True,
                )
    return rows


def measure(names: Iterable[str], jobs: int = 1) -> list[dict[str, str]]:
    """The receipt rows of *names*, sorted; batches of one seed run together."""
    by_seed: dict[str, list[str]] = {}
    for name in names:
        op = goal.operator(name)
        by_seed.setdefault(goal.seed_of(op).name, []).append(name)
    batches = [
        (seed, tuple(edits[i : i + BATCH]))
        for seed, edits in by_seed.items()
        for i in range(0, len(edits), BATCH)
    ]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        done = pool.map(measure_seed, *zip(*batches)) if batches else ()
        rows = [row for part in done for row in part]
    return sorted(rows, key=lambda r: (r["edit"], r["backend"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure")
    m.add_argument("out", type=Path)
    m.add_argument("--family")
    m.add_argument("--only", nargs="*")
    m.add_argument("--shard", default="0/1")
    m.add_argument("--jobs", type=int, default=1)
    m.add_argument("--update", action="store_true", help="keep OUT's other rows")
    sub.add_parser("report")
    args = parser.parse_args(argv)
    if args.cmd == "report":
        print(goal.report())
        return 0
    edits = goal.edits(args.family)
    if args.only:
        edits = [e for e in edits if e in args.only]
    k, n = map(int, args.shard.split("/"))
    rows = measure(edits[k::n], args.jobs)
    if args.update and args.out.exists():
        fresh = {r["edit"] for r in rows}
        kept = [r for r in json.loads(args.out.read_text()) if r["edit"] not in fresh]
        rows = sorted(rows + kept, key=lambda r: (r["edit"], r["backend"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, indent=1, sort_keys=True) + "\n")
    bad = [r for r in rows if not goal.agrees(r)]
    print(f"{len(rows)} cells, {len(bad)} not passing", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
