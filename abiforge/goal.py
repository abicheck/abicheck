"""The API goal: every edit class generated, proved and checked.

One row per edit class of ``abiforge.model.edit_model``, one column per track:

* ``generator``: some operator declares the class (``EditOp.edit_classes``);
* ``lean``: ``formal/fixtures/api_basis.csv`` holds a row for the class,
  computed from declarations by ``formal/lean/AbiLean/ApiBasis``;
* ``checker``: for every such row, ``receipts/api_goal/<family>.json`` holds a passing
  cell at stripped binary plus headers for each header backend, and the
  outcomes the compilers showed equal the ones Lean computed, for a client
  that uses what the edit changes.

The weight of a class is the number of surveyed libraries whose last release
step made such an edit (``research/standard-space/release-edits/classes.csv``)
plus one, so a class the survey never saw still counts. A track is done when
its weighted share is 100 %. Plan and status:
``docs/contribute/plans/abiforge-language-goal.md``.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.config import Config
from abiforge.model.edit_model import all_model_classes
from abiforge.model.edit_model_api import FAMILIES
from abiforge.model.edit_names import edited_names, mentioned_names
from abiforge.model.expect import VERDICT_RANK
from abiforge.model.seeds import SEEDS, Seed
from abiforge.operators import OP_BY_NAME, EditOp
from abiforge.run.consumers import CONSUMERS

ROOT = Path(__file__).resolve().parents[1]
LEAN_ROWS = ROOT / "formal/fixtures/api_basis.csv"
WEIGHTS = ROOT / "research/standard-space/release-edits/classes.csv"
#: One file per family of ``edit_model_api.FAMILIES``.
RECEIPTS = ROOT / "abiforge/receipts/api_goal"
TRACKS = ("generator", "lean", "checker")
#: The two readings of a header a class must pass under.
BACKENDS = ("castxml", "clang")

#: Edits whose break by rule no run on this platform shows, each with what
#: hides it. A client that never uses the edited declaration is no reason: it
#: gets a client that does. Empty: every row's client shows what Lean says.
HIDDEN: dict[str, str] = {}


@dataclass(frozen=True)
class LeanRow:
    cls: str
    edit: str
    old_client: str
    rebuilt: str


def classes() -> tuple[str, ...]:
    return tuple(f"{c.construct}/{c.name}" for c in all_model_classes())


def family_of(cls: str) -> str:
    construct = cls.split("/")[0]
    return next(f for f, members in FAMILIES.items() if construct in members)


@cache
def lean_rows() -> tuple[LeanRow, ...]:
    with LEAN_ROWS.open(encoding="utf-8", newline="") as f:
        return tuple(
            LeanRow(r["class"], r["edit"], r["old_client"], r["rebuilt"])
            for r in csv.DictReader(f)
        )


@cache
def weights() -> dict[str, int]:
    with WEIGHTS.open(encoding="utf-8", newline="") as f:
        seen = {r["class"]: int(r["libraries"]) for r in csv.DictReader(f)}
    return {cls: seen.get(cls, 0) + 1 for cls in classes()}


@cache
def receipt() -> tuple[dict[str, str], ...]:
    return tuple(
        row
        for path in sorted(RECEIPTS.glob("*.json"))
        for row in json.loads(path.read_text(encoding="utf-8"))
    )


def operator(name: str) -> EditOp:
    return OP_BY_NAME[name]


def edits(family: str | None = None) -> list[str]:
    """The operators to measure: every Lean row's, and every API basis edit."""
    names = [r.edit for r in lean_rows() if family in (None, family_of(r.cls))]
    names += [
        e.name
        for f in API_FAMILIES
        for e in f.edits
        if family in (None, *map(family_of, e.classes))
    ]
    return list(dict.fromkeys(names))


def digest(op: EditOp) -> str:
    """What the edit changes, old text and new: a receipt row is of this edit."""
    seed = seed_of(op)
    new = op.edit(seed.roles)
    text = json.dumps([[role, seed.roles[role], new[role]] for role in sorted(new)])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def seed_of(op: EditOp) -> Seed:
    """The first seed that carries *op*: the one its receipt is measured on."""
    return next(s for s in SEEDS if op.applies_to(s))


def unused(op: EditOp) -> str:
    """Why *op*'s clients say nothing about it: they name none of the
    declarations it changes. ``""`` when one does, or when there is nothing to
    name: an edit of a build option, or one that adds to an empty text."""
    seed = seed_of(op)
    new = op.edit(seed.roles)
    sides = [
        [
            (seed.roles[role][side], new[role][side])
            for role in new
            if not role.startswith("build.")
        ]
        for side in (0, 1)
    ]
    # A name the header does not change is one the source does.
    names = edited_names(sides[0]) or edited_names(sides[1])
    clients = CONSUMERS[seed.name].values()
    if not names or any(names & mentioned_names(text) for text in clients):
        return ""
    return f"no client names any of {', '.join(sorted(names))}"


def conflict(op: EditOp, row: LeanRow, config: Config) -> str:
    """How *op*'s expectation contradicts the outcomes Lean computed, or ``""``."""
    exp = op.expect(config)
    top = VERDICT_RANK[exp.verdict_max or "BREAKING"]
    low = VERDICT_RANK[exp.verdict_min]
    source_break = VERDICT_RANK["API_BREAK"]
    if row.old_client == "breaks":
        wrong = top <= source_break
    elif row.rebuilt == "rejects":
        # A stronger ceiling only where the edit states it, for the client whose
        # outcome the evidence cannot tell from this one's (`ApiEdit.verdict_max`).
        stated = exp.verdict_max is not None
        wrong = not low <= source_break <= top or (top > source_break and not stated)
    else:
        wrong = low > source_break
    if not wrong:
        return ""
    return (
        f"{op.name}: Lean says {row.old_client}/{row.rebuilt}, the operator "
        f"expects {exp.verdict_min}..{exp.verdict_max or 'BREAKING'}"
    )


def why_not(row: dict[str, str], lean: Iterable[LeanRow] | None = None) -> str:
    """Why a receipt row does not support its class, or ``""`` when it does."""
    if row["digest"] != digest(operator(row["edit"])):
        return "the edit changed since it was measured"
    hidden = row["cell"] == "non-observable" and row["edit"] in HIDDEN
    if row["cell"] != "agree" and not hidden:
        return f"{row['cell']}: {row['detail']}"
    if problem := unused(operator(row["edit"])):
        return problem
    computed = [
        r for r in (lean_rows() if lean is None else lean) if r.edit == row["edit"]
    ]
    if not computed:
        return "no Lean row"
    for r in computed:
        if row.get("old_client") != r.old_client and not (
            hidden and r.old_client == "breaks"
        ):
            return f"old client: Lean {r.old_client}, measured {row.get('old_client')}"
        if row.get("rebuilt") != r.rebuilt:
            return f"rebuilt: Lean {r.rebuilt}, measured {row.get('rebuilt')}"
    return ""


def agrees(row: dict[str, str]) -> bool:
    return not why_not(row)


def covered(track: str) -> frozenset[str]:
    """The classes *track* covers."""
    if track == "generator":
        return frozenset(c for op in OP_BY_NAME.values() for c in op.edit_classes)
    if track == "lean":
        return frozenset(r.cls for r in lean_rows())
    passed = {(r["edit"], r["backend"]) for r in receipt() if agrees(r)}
    by_class: dict[str, list[bool]] = {}
    for r in lean_rows():
        by_class.setdefault(r.cls, []).append(
            all((r.edit, backend) in passed for backend in BACKENDS)
        )
    return frozenset(cls for cls, ok in by_class.items() if all(ok))


def gaps(track: str) -> list[str]:
    """The classes *track* misses, the most frequent edits first."""
    done = covered(track)
    weight = weights()
    return sorted(
        (c for c in classes() if c not in done), key=lambda c: (-weight[c], c)
    )


def share(track: str, among: Collection[str] | None = None) -> float:
    """The weighted share of *among* (default: all classes) that *track* covers."""
    weight, done = weights(), covered(track)
    rows = classes() if among is None else among
    return sum(weight[c] for c in rows if c in done) / sum(weight[c] for c in rows)


def report() -> str:
    """The matrix as Markdown: one line per family, then every gap."""
    total = classes()
    lines = [
        "| Family | Classes | Weight | Generator | Lean | Checker |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    groups = {f: [c for c in total if family_of(c) == f] for f in FAMILIES}
    for name, members in [*groups.items(), ("**all**", list(total))]:
        cells = " | ".join(f"{share(t, members):.1%}" for t in TRACKS)
        weight = sum(weights()[c] for c in members)
        lines.append(f"| {name} | {len(members)} | {weight} | {cells} |")
    for track in TRACKS:
        missing = gaps(track)
        lines.append(f"\n{track}: {len(missing)} classes missing")
        lines += [f"  {weights()[c]:3} {c}" for c in missing]
    return "\n".join(lines)
