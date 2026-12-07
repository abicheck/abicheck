"""Judge one cell: its expectation, witnesses, execution reconciliation and known gap.

A cell's final expectation is assembled from several owners: the operator's
``EditOp.expect`` (base, rules, observability floor, binary licences, layout
flag), the binary facts the licences read off the built pair
(``run/binfacts.py``), the witness claims pinned to the pair
(``run/witness.py``), the execution oracle's truth, and the recorded gap a
mismatch may fall under (``known.py``). :func:`judge_cell` is the one place
that assembles them, so every caller judges a cell against the same
expectation: ``run/cells.run_cell`` (the full cell, with the oracle) and
``run/harness.run_operator`` (the quick check, without it).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from abiforge.checkers.protocol import Judgement
from abiforge.known import Known, known_mismatch
from abiforge.model.config import Config
from abiforge.model.expect import ExecTruth, Expectation, Reconciled, reconcile
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed
from abiforge.run.binfacts import binary_facts
from abiforge.run.witness import with_witnesses


@dataclass(frozen=True)
class JudgedCell:
    """One cell's judgement: the expectation it was judged against, the
    execution truth, the reconciled class and, for a mismatch, the recorded gap
    that covers its exact signature (``None`` when none does)."""

    expectation: Expectation
    truth: ExecTruth
    reconciled: Reconciled
    known: Known | None


def judge_cell(
    op: EditOp,
    seed: Seed,
    config: Config,
    pair: tuple[Path, Path],
    judgement: Judgement,
    truth: Callable[[], ExecTruth],
) -> JudgedCell:
    """Judge the checker's *judgement* of the built *pair* against the cell's truth.

    *pair* is the (old, new) library paths. *truth* yields the execution
    oracle's truth and is called only after the expectation is assembled, so
    a caller without an oracle passes a constant.
    """
    old_so, new_so = pair
    # The licences read the built pair with binutils, never the checker's answer.
    # Read the pair only when the operator licenses something: most cells never
    # need binutils, and the reader is ELF-or-Mach-O (see run/binfacts.py).
    facts = binary_facts(old_so, new_so) if op.licences else {}
    exp = with_witnesses(op.expect(config, facts), op, seed, old_so, new_so)
    exec_truth = truth()
    reconciled = reconcile(
        exec_truth,
        exp,
        judgement.verdict,
        judgement.kinds,
        disclosed=judgement.disclosed,
        evidence=config.evidence_set.atoms,
        findings=judgement.findings,
        unresolved_exports=judgement.unresolved_exports,
    )
    known = (
        known_mismatch(op.name, seed.name, config) if reconciled.is_mismatch else None
    )
    return JudgedCell(exp, exec_truth, reconciled, known)
