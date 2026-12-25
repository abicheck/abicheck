"""The common library edits judged under each evidence lane.

    python -m abiforge.run.common_lanes [--only SUBSTRING] [--lane LANE] [--shard I/N]

A lane is what the checker reads: a stripped binary with headers parsed by
CastXML, the same with headers parsed by Clang, and debug info alone. The cells
are ordinary corpus cells (``cells.run_cell``), so the old program, the layout
probe and the rebuilt client judge each edit beside the checker. The snapshots
come from the full dump workflow a user runs (``PUBLIC_DUMP_ENV``): it decides
which declarations are public, and much of a common edit turns on that. Both
sides are saved, and the old one is read back (``CellContext.stored``): the old
version of a library is a stored snapshot in practice, and what the file loses or
the writer refuses is a wrong answer too.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

from abiforge.checkers.abicheck import PUBLIC_DUMP_ENV
from abiforge.model.common_seeds import STEPS
from abiforge.model.config import STANDARD_BY_NAME, Config, Toolchain, default_config
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import SEED_BY_NAME, Seed
from abiforge.operators.common import COMMON_OPERATORS
from abiforge.run.cells import CellContext, CellResult, run_cell
from abiforge.run.harness import CompileError
from abiforge.run.toolchains import build_toolchains

#: lane -> (the evidence the checker reads, producer family)
LANES: dict[str, tuple[dict[str, object], str]] = {
    "castxml": (
        {"evidence": "headers", "stripped": True, "header_backend": "castxml"},
        "gcc",
    ),
    "clang": (
        {"evidence": "headers", "stripped": True, "header_backend": "clang"},
        "clang",
    ),
    "debug_info": ({"evidence": "dwarf"}, "gcc"),
}


def lane_config(op: EditOp, lang: str, lane: str, producer: Toolchain) -> Config:
    changes = dict(LANES[lane][0])
    if op.standards:
        changes["std"] = STANDARD_BY_NAME["c++20"]
    return default_config(lang, producer).with_(**changes)


def seed_of(op: EditOp) -> Seed:
    return SEED_BY_NAME[STEPS[op.name][0].name]


def producer_for(lane: str) -> Toolchain | None:
    """The newest installed compiler of the lane's family, or any other."""
    installed = build_toolchains()
    wanted = [t for t in installed if t.family == LANES[lane][1]]
    return next(iter([*wanted[-1:], *installed[-1:]]), None)


def failure(cell: CellResult) -> str | None:
    """Why *cell* is not a pass, with the checker's exact answer, or None."""
    if cell.status in ("not-applicable", "unavailable"):
        return None
    rec = cell.reconciled
    if rec is not None and not rec.is_mismatch:
        return None
    problems = "; ".join(rec.problems) if rec is not None else cell.reason
    detail = f" ({rec.detail})" if rec is not None and rec.detail else ""
    return f"{cell.cls}: {cell.verdict} {sorted(cell.kinds)}: {problems}{detail}"


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", default="")
    parser.add_argument("--lane", choices=tuple(LANES), action="append")
    parser.add_argument("--shard", default="0/1", help="I/N: every N-th cell from I")
    args = parser.parse_args(None if argv is None else list(argv))
    index, count = (int(x) for x in args.shard.split("/"))
    cells = [
        (op, lane)
        for lane in args.lane or LANES
        for op in COMMON_OPERATORS
        if args.only in op.name
    ][index::count]
    os.environ[PUBLIC_DUMP_ENV] = "1"
    bad = 0
    with tempfile.TemporaryDirectory(prefix="abiforge-lanes-") as tmp:
        ctx = CellContext.at(Path(tmp), stored=True)
        for op, lane in cells:
            producer = producer_for(lane)
            if producer is None:
                print(f"{lane}: no compiler installed")
                continue
            seed = seed_of(op)
            try:
                config = lane_config(op, seed.lang, lane, producer)
                why = failure(run_cell(op, seed, config, ctx))
            except CompileError as exc:
                why = f"does not build: {exc}"
            except Exception as exc:  # the checker crashed: an answer to report
                why = f"crash: {type(exc).__name__}: {exc}"
            if why:
                bad += 1
                print(f"{lane} {op.name}: {why}", flush=True)
    print(f"{bad} of {len(cells)} cells fail")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
