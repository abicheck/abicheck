"""The API goal for two edits at once: which pairs of classes are covered.

One row per pair of edit classes that can interact
(``abiforge.model.edit_pairs``), the columns those of ``abiforge.goal``:

* ``generator``: two edits of ``abiforge.model.pairs``, one of each class, that
  meet in the declarations and compose;
* ``lean``: ``formal/fixtures/api_pairs.csv`` holds the outcomes
  ``AbiLean.ApiBasis.Pairs`` computed for them;
* ``checker``: ``receipts/api_pairs.csv`` holds a passing cell for each header
  backend: gcc and clang showed what Lean computed, no edit is missing from the
  report, and the verdict fits the outcomes.

The weight of a pair is the number of surveyed libraries whose last release step
made both edits (``research/standard-space/release-edits/together.csv``). A pair
no library made has no weight; it stays in the count. A pair that cannot interact
needs no cell: ``AbiLean.ApiBasis.Composition`` proves its outcome.
"""

from __future__ import annotations

import csv
import hashlib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from abiforge.model.edit_model_api import FAMILIES
from abiforge.model.edit_pairs import Pair, interacting_pairs
from abiforge.model.expect import VERDICT_RANK
from abiforge.model.pairs.base import BASE, client
from abiforge.model.pairs.changes import Edit
from abiforge.model.pairs.edits import EDITS, together
from abiforge.model.pairs.meeting import meets
from abiforge.model.pairs.release import Gone, Release, header, source

ROOT = Path(__file__).resolve().parents[1]
TOGETHER = ROOT / "research/standard-space/release-edits/together.csv"
LEAN_ROWS = ROOT / "formal/fixtures/api_pairs.csv"
RECEIPT = ROOT / "abiforge/receipts/api_pairs.csv"
TRACKS = ("generator", "lean", "checker")
BACKENDS = ("castxml", "clang")
#: What Lean's matrix writes for each pair of outcomes; ``.`` is no pair.
CODES = {
    "a": ("keeps", "accepts"),
    "d": ("keeps", "differs"),
    "r": ("keeps", "rejects"),
    "A": ("breaks", "accepts"),
    "D": ("breaks", "differs"),
    "R": ("breaks", "rejects"),
}
_OLD = {"keeps": 0, "breaks": 1}
_REBUILT = {"accepts": 0, "differs": 1, "rejects": 2}

Outcome = tuple[str, str]
#: The names of two edits, in the order of the edit list.
Cell = tuple[str, str]


@cache
def weights() -> dict[Pair, int]:
    """In how many libraries' last step both classes of a pair occur."""
    steps: dict[str, dict[str, int]] = defaultdict(dict)
    with TOGETHER.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            steps[row["library"]][row["class"]] = int(row["count"])
    out = dict.fromkeys(interacting_pairs(), 0)
    for a, b in out:
        out[a, b] = sum(
            a in step and b in step and (a != b or step[a] > 1)
            for step in steps.values()
        )
    return out


def _apart(x: Edit, y: Edit) -> bool:
    """One of them repairs a third edit, and says nothing beside this one."""
    return bool(x.after or y.after) and x.after != y.name and y.after != x.name


def release_of(cell: tuple[str, ...]) -> Release:
    """The release after the edits of *cell*: one, or two in list order, the
    edit another repairs first."""
    by_name = {e.name: e for e in EDITS}
    if len(cell) == 1:
        edit = by_name[cell[0]]
        return edit.apply(by_name[edit.after].apply(BASE) if edit.after else BASE)
    x, y = (by_name[name] for name in cell)
    return together(y, x) if x.after else together(x, y)


@cache
def cells() -> dict[Pair, tuple[Cell, ...]]:
    """Every cell of two edits that meet and compose, by the class pairs it is
    an instance of."""
    of_class: dict[str, list[int]] = defaultdict(list)
    for i, e in enumerate(EDITS):
        for cls in e.classes:
            of_class[cls].append(i)
    usable: dict[tuple[int, int], bool] = {}

    def ok(i: int, j: int) -> bool:
        if (i, j) not in usable:
            x, y = EDITS[i], EDITS[j]
            good = not _apart(x, y) and meets(x, y)
            if good:
                try:
                    release_of((x.name, y.name))
                except Gone:
                    good = False
            usable[i, j] = good
        return usable[i, j]

    out = {}
    for a, b in interacting_pairs():
        both = {
            (min(i, j), max(i, j))
            for i in of_class.get(a, ())
            for j in of_class.get(b, ())
            if i != j
        }
        found = tuple(
            (EDITS[i].name, EDITS[j].name) for i, j in sorted(both) if ok(i, j)
        )
        if found:
            out[a, b] = found
    return out


@cache
def plan() -> tuple[Cell, ...]:
    """The cells to measure, one per class pair and the heaviest first. Before
    them, every cell whose computed outcome is not the worse one of its two edits:
    one edit undoes the other there, or two harmless ones do harm."""
    weight = weights()
    computed = lean()
    chosen: dict[Cell, None] = {}
    for found in cells().values():
        for x, y in found:
            both = computed.get((x, y))
            alone = computed.get((x,)), computed.get((y,))
            if both and alone[0] and alone[1] and both != worse(alone[0], alone[1]):
                chosen[x, y] = None
    by_weight = sorted(cells(), key=lambda p: (-weight[p], p))
    for pair in by_weight:
        if not any(cell in chosen for cell in cells()[pair]):
            chosen[cells()[pair][0]] = None
    return tuple(chosen)


def digest(cell: tuple[str, ...]) -> str:
    """The edited texts and the client: a receipt row is of these."""
    release = release_of(cell)
    text = "\0".join((header(release), source(release), client()))
    return hashlib.sha256(text.encode()).hexdigest()[:10]


# --- Lean --------------------------------------------------------------------


@cache
def lean() -> dict[tuple[str, ...], Outcome]:
    """The outcomes Lean computed: of each edit alone and of each two."""
    out: dict[tuple[str, ...], Outcome] = {}
    if not LEAN_ROWS.exists():
        return out
    with LEAN_ROWS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    names = [r["edit"] for r in rows]
    for i, row in enumerate(rows):
        if row["alone"] in CODES:
            out[(row["edit"],)] = CODES[row["alone"]]
        for j, code in enumerate(row["with_later"], i + 1):
            if code in CODES:
                out[row["edit"], names[j]] = CODES[code]
    return out


def worse(a: Outcome, b: Outcome) -> Outcome:
    """The worse outcome for each client, which two independent edits have."""
    return (
        max(a[0], b[0], key=_OLD.__getitem__),
        max(a[1], b[1], key=_REBUILT.__getitem__),
    )


def milder(a: Outcome, b: Outcome) -> bool:
    return _OLD[a[0]] < _OLD[b[0]] or _REBUILT[a[1]] < _REBUILT[b[1]]


# --- the receipt -------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    """One measured cell on one backend; ``cell`` has one name for an edit alone."""

    cell: tuple[str, ...]
    backend: str
    digest: str
    old_client: str
    rebuilt: str
    verdict: str
    #: The edits the report does not show.
    hidden: tuple[str, ...]

    @property
    def outcome(self) -> Outcome:
        return self.old_client, self.rebuilt


_COLUMNS = ("cell", "backend", "digest", "old_client", "rebuilt", "verdict", "hidden")


def read_receipt(path: Path = RECEIPT) -> dict[tuple[tuple[str, ...], str], Row]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        rows = [
            Row(
                tuple(r["cell"].split("+")),
                r["backend"],
                r["digest"],
                r["old_client"],
                r["rebuilt"],
                r["verdict"],
                tuple(r["hidden"].split()),
            )
            for r in csv.DictReader(f)
        ]
    return {(r.cell, r.backend): r for r in rows}


def write_receipt(rows: Iterable[Row], path: Path = RECEIPT) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(_COLUMNS)
        for r in sorted(rows, key=lambda r: (r.cell, r.backend)):
            w.writerow(
                (
                    "+".join(r.cell),
                    r.backend,
                    r.digest,
                    r.old_client,
                    r.rebuilt,
                    r.verdict,
                    " ".join(r.hidden),
                )
            )


def floor(outcome: Outcome) -> str:
    """The mildest verdict a release with this outcome may get."""
    if outcome[0] == "breaks":
        return "BREAKING"
    return "API_BREAK" if outcome[1] == "rejects" else "NO_CHANGE"


def verdict_problem(row: Row, alone: Iterable[Row]) -> str:
    """Why the verdict of a pair does not follow from its clients and from the
    verdicts of its two edits alone, or ``""``."""
    singles = list(alone)
    rank = VERDICT_RANK
    if rank[row.verdict] < rank[floor(row.outcome)]:
        return f"{row.verdict} is milder than {'/'.join(row.outcome)}"
    top = max((s.verdict for s in singles), key=rank.__getitem__)
    joined = singles[0].outcome
    for s in singles[1:]:
        joined = worse(joined, s.outcome)
    if rank[row.verdict] < rank[top] and not milder(row.outcome, joined):
        return f"{row.verdict} is milder than {top} of one edit alone"
    needed = max(rank[top], rank[floor(row.outcome)])
    if rank[row.verdict] > needed:
        return f"{row.verdict} is stricter than its edits and its clients"
    return ""


def why_not(
    cell: Cell, backend: str, rows: dict[tuple[tuple[str, ...], str], Row]
) -> str:
    """Why the receipt does not support *cell* on *backend*, or ``""``."""
    parts = [(cell, backend), *(((name,), backend) for name in cell)]
    found = [rows.get(part) for part in parts]
    for part, row in zip(parts, found):
        if row is None:
            return f"{'+'.join(part[0])} is not measured"
        if row.digest != digest(part[0]):
            return f"{'+'.join(part[0])} changed since it was measured"
        computed = lean().get(part[0])
        if computed is not None and computed != row.outcome:
            return (
                f"{'+'.join(part[0])}: Lean {'/'.join(computed)}, "
                f"measured {'/'.join(row.outcome)}"
            )
    pair, *alone = (row for row in found if row is not None)
    if pair.hidden:
        return f"not in the report: {', '.join(pair.hidden)}"
    return verdict_problem(pair, alone)


@cache
def _passed() -> frozenset[Cell]:
    rows = read_receipt()
    measured = {c for c, _ in rows if len(c) == 2}
    return frozenset(
        (c[0], c[1])
        for c in measured
        if all(not why_not((c[0], c[1]), b, rows) for b in BACKENDS)
    )


def covered(track: str) -> frozenset[Pair]:
    if track == "generator":
        return frozenset(cells())
    good = frozenset(lean()) if track == "lean" else _passed()
    failed = _failed() if track == "checker" else frozenset()
    return frozenset(
        pair
        for pair, found in cells().items()
        if any(c in good for c in found) and not any(c in failed for c in found)
    )


@cache
def _failed() -> frozenset[Cell]:
    """Measured cells that do not pass: a class pair with one is not covered."""
    measured = {(c[0], c[1]) for c, _ in read_receipt() if len(c) == 2}
    return frozenset(measured - _passed())


def _family(pair: Pair) -> tuple[str, str]:
    def of(cls: str) -> str:
        return next(f for f, m in FAMILIES.items() if cls.split("/")[0] in m)

    a, b = of(pair[0]), of(pair[1])
    return (a, b) if a <= b else (b, a)


def share(track: str, among: Iterable[Pair]) -> tuple[float, int]:
    """The weighted share *track* covers, and the number of pairs."""
    weight, done, pairs = weights(), covered(track), list(among)
    total = sum(weight[p] for p in pairs)
    return (
        sum(weight[p] for p in pairs if p in done) / total if total else 1.0,
        sum(p in done for p in pairs),
    )


def report(top: int = 25) -> str:
    """The shares per pair of families, and the heaviest pairs not covered."""
    weight = weights()
    groups: dict[tuple[str, str], list[Pair]] = defaultdict(list)
    for pair in weight:
        groups[_family(pair)].append(pair)
    seen = [p for p, w in weight.items() if w]
    lines = [
        "| Pairs of | Pairs | Weight | Generator | Lean | Checker |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    table = [
        *((" x ".join(k), v) for k, v in sorted(groups.items())),
        ("**seen together in a release**", seen),
        ("**all that can interact**", list(weight)),
    ]
    for name, pairs in table:
        cells_ = " | ".join(
            f"{part:.1%} ({count})" for part, count in (share(t, pairs) for t in TRACKS)
        )
        lines.append(
            f"| {name} | {len(pairs)} | {sum(weight[p] for p in pairs)} | {cells_} |"
        )
    rows = read_receipt()
    for cell in sorted(_failed()):
        problem = next(filter(None, (why_not(cell, b, rows) for b in BACKENDS)))
        lines.append(f"\nfails: {'+'.join(cell)}: {problem}")
    for track in TRACKS:
        done = covered(track)
        rest = sorted((p for p in seen if p not in done), key=lambda p: (-weight[p], p))
        lines.append(f"\n{track}: {len(rest)} pairs seen in a release are open")
        lines += [f"  {weight[p]:3} {p[0]} + {p[1]}" for p in rest[:top]]
    return "\n".join(lines)
