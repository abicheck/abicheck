#!/usr/bin/env python3
"""Record disposition traces while abiforge runs its edit corpus (E11).

Every (operator, seed) cell of abiforge's default matrix is built with one
compiler and compared through abicheck, exactly as
``tests/test_abi_edit_corpus.py`` does, with :mod:`disposition_trace`
recording each disposition pipeline run. The traces are written as JSON for
``check_trace.py``.

    python3 formal/tla/trace_corpus.py --out traces.json [--compiler gcc]
        [--limit N] [--only OP_NAME ...] [--sparse] [--jobs N]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from multiprocessing import get_context
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))  # abiforge lives at the repo root

from disposition_trace import recording  # noqa: E402

from abiforge.model.config import Toolchain, default_config  # noqa: E402
from abiforge.operators import matrix  # noqa: E402
from abiforge.run.harness import (  # noqa: E402
    BaselineCache,
    CompileError,
    _as_config,
    run_operator,
)


def _applies(op, seed) -> bool:  # type: ignore[no-untyped-def]
    placeholder = Toolchain("gcc", 0, "gcc", "g++")
    return op.requires(default_config(seed.lang, placeholder)) is None


def sparse(cells):  # type: ignore[no-untyped-def]
    """One cell per operator; the least-used of its seeds, first on a tie."""
    seeds: dict = {}
    for op, seed in cells:
        seeds.setdefault(op.name, (op, []))[1].append(seed)
    used: Counter[str] = Counter()
    chosen = []
    for op, candidates in seeds.values():
        seed = min(candidates, key=lambda s: used[s.name])
        used[seed.name] += 1
        chosen.append((op, seed))
    return chosen


# The cells of this run, set before the workers fork: operators hold functions
# that do not pickle.
_CELLS: list = []


@cache
def _baselines(root: Path) -> BaselineCache:
    """This worker's baseline builds, shared by the cells it runs."""
    return BaselineCache(root / f"baseline{os.getpid()}")


def _run_cell(index: int, compiler: str, root: Path) -> tuple[list[dict], str]:
    """The cell's traces, or why it was skipped."""
    op, seed = _CELLS[index]
    label = f"{op.name}/{seed.name}/{compiler}"
    with recording(label) as rec:
        try:
            cfg = _as_config(seed, compiler)
            run_operator(op, seed, cfg, _baselines(root), root / f"cell{index}")
        except CompileError as exc:
            # Only a cell the toolchain cannot build is skipped (e.g. the
            # -m32/-mx32 rebuilds without multilib). A comparison or
            # pipeline exception propagates: skipping it would drop
            # exactly the run trace validation exists to check.
            return rec.traces, f"skip {label}: {type(exc).__name__}: {str(exc)[:120]}"
    return rec.traces, ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--compiler", default="gcc")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", nargs="*", default=())
    ap.add_argument(
        "--sparse",
        action="store_true",
        help="run each operator on one seed, rotating through its seeds",
    )
    a = ap.parse_args(argv)
    cells = [(op, seed) for op, seed in matrix() if _applies(op, seed)]
    if a.only:
        cells = [(op, s) for op, s in cells if op.name in a.only]
    if a.sparse:
        cells = sparse(cells)
    if a.limit:
        cells = cells[: a.limit]
    _CELLS[:] = cells
    traces: list[dict] = []
    failed = 0
    with (
        tempfile.TemporaryDirectory() as tmp,
        ProcessPoolExecutor(a.jobs, mp_context=get_context("fork")) as pool,
    ):
        run = partial(_run_cell, compiler=a.compiler, root=Path(tmp))
        # In cell order, whatever order the workers finish in.
        for recorded, skipped in pool.map(run, range(len(cells))):
            traces += recorded
            if skipped:
                failed += 1
                print(skipped)
    a.out.write_text(json.dumps(traces, indent=1) + "\n")
    ran = len(cells) - failed
    print(f"cells={len(cells)} ran={ran} skipped={failed} traces={len(traces)}")
    return 0 if ran else 2


if __name__ == "__main__":
    sys.exit(main())
