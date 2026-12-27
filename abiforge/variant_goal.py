"""The variants goal: every scheduled instance generated, proved and checked.

``abiforge.goal`` measures one representative edit per class. This module
measures the instances ``abiforge.model.api_variants.schedule`` lists for each
class: other types, places, scopes, spellings and standards. An instance is
covered on a track when

* ``generator``: a schema writes it (``schedule.renderer``);
* ``lean``: ``formal/fixtures/api_variants.csv`` holds its computed outcomes;
* ``checker``: gcc and clang showed those outcomes, and the checker's verdict
  from the stripped library and the header lies in the bounds they imply, with
  the CastXML and the Clang backend.

A class counts with its survey weight times the share of its instances that
are covered. The receipt of a class names the digest of all its library pairs
and every instance that does not pass, so a changed template makes it stale.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass
from functools import cache

from abiforge import goal
from abiforge.model.api_variants import schedule
from abiforge.model.api_variants.core import Instance, Pair
from abiforge.model.config import Toolchain, default_config
from abiforge.model.expect import VERDICT_RANK

ROWS = goal.ROOT / "formal/fixtures/api_variants.csv"
#: One file per construct.
RECEIPTS = goal.ROOT / "abiforge/receipts/api_variants"
TRACKS = goal.TRACKS
_COLUMNS = "class,type,new_type,position,context,spelling,std"
_GCC = Toolchain("gcc", 13, "gcc", "g++")


@dataclass(frozen=True)
class Computed:
    """What Lean computed for one instance."""

    old_client: str
    rebuilt: str
    #: ``yes``: a run must show the break; ``may``: this platform can hide it.
    shown: str
    #: What a client sees that uses more of the declaration than this one.
    others: str


@cache
def scheduled() -> dict[str, tuple[Instance, ...]]:
    return {cls: schedule.instances(cls) for cls in goal.classes()}


def written() -> list[Instance]:
    """The instances a generator writes, in schedule order."""
    return [i for rows in scheduled().values() for i in rows if schedule.renderer(i)]


@cache
def computed() -> dict[str, Computed]:
    out = {}
    with ROWS.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        next(reader)
        for row in reader:
            if row[7]:
                out[",".join(row[:7])] = Computed(*row[7:])
    return out


def schedule_csv() -> str:
    """The input of ``ApiVariantsExport.lean``: every written instance."""
    return "\n".join([_COLUMNS, *(i.key for i in written())]) + "\n"


# --- the verdict a pair of outcomes allows -----------------------------------


@cache
def _stated(cls: str) -> dict[tuple[str, str], tuple[int, bool]]:
    """Per outcome pair, the ceiling the class's basis edits state (rank) and
    whether each of them requires a finding."""
    out: dict[tuple[str, str], tuple[int, bool]] = {}
    for row in goal.lean_rows():
        if row.cls != cls:
            continue
        op = goal.operator(row.edit)
        config = default_config(goal.seed_of(op).lang, _GCC)
        exp = op.expect(config.with_(evidence="headers", stripped=True))
        top = VERDICT_RANK[exp.verdict_max or "BREAKING"]
        named = bool(exp.expected or exp.any_of)
        key = (row.old_client, row.rebuilt)
        had = out.get(key, (0, True))
        out[key] = (max(top, had[0]), named and had[1])
    return out


def bounds(cls: str, c: Computed) -> tuple[int, int, bool]:
    """``(lowest rank, highest rank, whether a finding is required)``."""
    rank = VERDICT_RANK
    low = rank["NO_CHANGE"]
    high = rank["COMPATIBLE"]
    if c.old_client == "breaks":
        low = high = rank["BREAKING"]
    elif c.rebuilt == "rejects":
        low = high = rank["API_BREAK"]
    elif c.rebuilt == "differs":
        low, high = rank["COMPATIBLE"], rank["API_BREAK"]
    if cls.endswith("became_inline"):
        # A client now compiles the body into itself and stops following the
        # library's own, also where the library still exports the function.
        high = max(high, rank["COMPATIBLE_WITH_RISK"])
    if c.others != "accepts":
        high = max(high, rank["BREAKING" if c.others == "breaks" else "API_BREAK"])
    stated, named = _stated(cls).get((c.old_client, c.rebuilt), (0, False))
    return low, max(high, stated), named or c.rebuilt == "differs"


def why_not(inst: Instance, c: Computed | None, row: Mapping[str, str]) -> str:
    """Why a measured *row* does not support *inst*, or ``""``."""
    if c is None:
        return "no Lean row"
    seen = False
    for family in ("gcc", "clang"):
        if row[family] == "unavailable":
            continue
        old, _, rebuilt = row[family].partition("/")
        hidden = c.old_client == "breaks" and c.shown == "may" and old == "keeps"
        if (old != c.old_client and not hidden) or rebuilt != c.rebuilt:
            return f"{family}: Lean {c.old_client}/{c.rebuilt}, measured {row[family]}"
    low, high, named = bounds(inst.cls, c)
    if inst.cls == "static_member/static_member_added":
        if inst.context == "class_template":
            # gcc exports it as STB_GNU_UNIQUE, and a library with such a symbol
            # is never unloaded (gABI extension, glibc ``dlclose``).
            high = max(high, VERDICT_RANK["COMPATIBLE_WITH_RISK"])
    names = {v: k for k, v in VERDICT_RANK.items()}
    for backend in goal.BACKENDS:
        said = row.get(f"{backend} said")
        if said is None:
            continue
        seen = True
        verdict, _, kinds = said.partition(" ")
        rank = VERDICT_RANK.get(verdict)
        if rank is None:
            return f"{backend}: {said}"
        if not low <= rank <= high:
            wanted = f"{names[low]}..{names[high]}"
            return f"{backend}: {wanted}, said {verdict} [{kinds}]"
        if named and not kinds:
            return f"{backend}: {verdict} without a finding"
    return "" if seen else "no compiler has the standard"


# --- receipts ----------------------------------------------------------------


def _shown(pair: Pair) -> list[object]:
    """*pair* as the digest reads it; further headers only where there are any."""
    *texts, files = astuple(pair)
    return [*texts, files] if any(files) else texts


def digest(instances: Iterable[Instance]) -> str:
    """What the instances of a class change, all library pairs together."""
    text = json.dumps([[i.key, _shown(schedule.render(i))] for i in instances])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@cache
def receipt() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for path in sorted(RECEIPTS.glob("*.json")):
        out.update(json.loads(path.read_text(encoding="utf-8")))
    return out


def measured(cls: str) -> list[Instance]:
    """The instances of *cls* the receipts hold. ``measured`` lists them where
    a run covered only some; without it they are all the generator writes."""
    found = receipt().get(cls)
    if found is None:
        return []
    keys = found.get("measured")
    if keys is None:
        return [i for i in scheduled()[cls] if schedule.renderer(i)]
    assert isinstance(keys, list)
    return [Instance.parse(k) for k in keys]


def open_cells(cls: str) -> dict[str, str]:
    """The measured instances of *cls* that do not pass, each with its reason."""
    cells = receipt().get(cls, {}).get("open", {})
    assert isinstance(cells, dict)
    return cells


def covered(track: str, cls: str) -> int:
    """How many scheduled instances of *cls* the track covers."""
    rows = [i for i in scheduled()[cls] if schedule.renderer(i)]
    if track == "generator":
        return len(rows)
    if track == "lean":
        return sum(i.key in computed() for i in rows)
    return len(measured(cls)) - len(open_cells(cls))


def share(track: str, among: Iterable[str]) -> float:
    """The weighted share of the instances of *among* that *track* covers."""
    weight = goal.weights()
    rows = list(among)
    done = sum(weight[c] * covered(track, c) / len(scheduled()[c]) for c in rows)
    return done / sum(weight[c] for c in rows)


@dataclass(frozen=True)
class Cause:
    """Why some instances are open, and which: values an instance must have."""

    reason: str
    classes: tuple[str, ...]
    where: Mapping[str, tuple[str, ...]]

    def explains(self, inst: Instance) -> bool:
        return inst.cls in self.classes and all(
            getattr(inst, factor) in values for factor, values in self.where.items()
        )


CAUSES: tuple[Cause, ...] = (
    Cause(
        "gcc takes a C23 enumeration and its underlying type for one type in a "
        "callback's parameter list; the Lean model rejects the pair",
        ("typedef/retarget_same_size",),
        {
            "type": ("enum_fixed",),
            "std": ("c23",),
            "position": ("callback_parameter",),
        },
    ),
    Cause(
        "CastXML: an enumeration or a character type that becomes the integer type "
        "of its representation is graded by the slot it is spelled in",
        (
            "struct/retype_same_layout",
            "union/union_member_retyped_same_size",
            "typedef/retarget_same_size",
            "variable/retyped_same_size",
        ),
        {"type": ("enum_fixed", "enum_class", "char", "char8", "char16")},
    ),
    Cause(
        "Clang: a member of a class template that leaves the header, where an "
        "explicit instantiation exports it on both sides, gets no finding",
        ("method/became_out_of_line", "special_member/ctor_became_out_of_line"),
        {"context": ("class_template",)},
    ),
    Cause(
        "a callback type written out and named by a typedef compare as two types "
        "when a parameter leads to a nullptr_t (Clang) or a C vector (CastXML)",
        ("callback/callback_typedef_added", "callback/callback_typedef_removed"),
        {"type": ("nullptr", "vector")},
    ),
    Cause(
        "Clang: a char8_t overload added to a class template beside another one "
        "reads as a char8_t migration of that one",
        ("method/overload_added", "special_member/ctor_overload_added"),
        {"type": ("char8",), "context": ("class_template",)},
    ),
    Cause(
        "CastXML in an inline namespace: a private member function that goes, or "
        "a deleted overload that gets a body, is graded as a public change",
        ("method/nonpublic_method_removed", "method/undeleted"),
        {"context": ("inline_namespace",)},
    ),
)


def cause_of(inst: Instance) -> str:
    return next((c.reason for c in CAUSES if c.explains(inst)), "")


def report() -> str:
    """One line per construct, then the classes with open instances."""
    groups: dict[str, list[str]] = {}
    for cls in goal.classes():
        groups.setdefault(cls.split("/")[0], []).append(cls)
    weight = goal.weights()
    order = sorted(groups, key=lambda g: -sum(weight[c] for c in groups[g]))
    lines = [
        "| Construct | Weight | Instances | Generator | Lean | Checker |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, members in [
        *((g, groups[g]) for g in order),
        ("**all**", list(goal.classes())),
    ]:
        cells = " | ".join(f"{share(t, members):.1%}" for t in TRACKS)
        count = sum(len(scheduled()[c]) for c in members)
        total = sum(weight[c] for c in members)
        lines.append(f"| {name} | {total} | {count} | {cells} |")
    lines.append("\nOpen instances, the most frequent classes first:")
    for cls in sorted(goal.classes(), key=lambda c: (-weight[c], c)):
        rows = scheduled()[cls]
        unwritten = len(rows) - covered("generator", cls)
        failing = len(open_cells(cls))
        waiting = len(rows) - unwritten - len(measured(cls))
        if unwritten or failing or waiting:
            lines.append(
                f"  {weight[cls]:3} {cls}: {unwritten} without a generator, "
                f"{waiting} not measured, {failing} not passing, of {len(rows)}"
            )
    return "\n".join(lines)


__all__ = [
    "Computed",
    "RECEIPTS",
    "ROWS",
    "CAUSES",
    "bounds",
    "cause_of",
    "computed",
    "covered",
    "digest",
    "measured",
    "open_cells",
    "receipt",
    "report",
    "schedule_csv",
    "scheduled",
    "share",
    "why_not",
    "written",
]
