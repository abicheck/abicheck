# SPDX-License-Identifier: Apache-2.0
"""abicheck's intermediate results, one reader per pipeline phase.

Each reader returns the neutral claim vocabulary, so ``run/phase_campaign``
can hold every phase to the same measurements. The phases run through the
public request workflow, on snapshots that went through storage once.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.claim_reports import (
    from_changes,
    from_json,
    from_sarif,
    to_report,
)
from abiforge.checkers.kind_catalog import default_verdict
from abiforge.model.claims import Claim, Key, Value

if TYPE_CHECKING:
    from abicheck.model import AbiSnapshot

#: What ``snapshot_facts`` states. A fact of these that a snapshot leaves out is
#: lost, even when it leaves it out everywhere.
SNAPSHOT_ASPECTS = frozenset(
    {
        "record.size",
        "record.align",
        "field.offset",
        "field.width",
        "enum.value",
        "function.arity",
        "function.variadic",
        "function.return_depth",
        "function.param_depth",
        "symbol.binding",
        "symbol.visibility",
        "symbol.size",
    }
)

#: The process exit code each decision asks for under the default policy.
EXIT_CODES = {"BREAKING": 4, "API_BREAK": 2}


@dataclass(frozen=True)
class Phases:
    """What every phase of one comparison said."""

    extracted: tuple[dict[Key, Value], dict[Key, Value]]
    restored: tuple[dict[Key, Value], dict[Key, Value]]
    detected: tuple[Claim, ...]
    classified: tuple[Claim, ...]
    #: (kind, symbol) of every finding the disposition ledger accounts for.
    recorded: Counter[tuple[str, str | None]]
    verdict: str
    exit_code: int
    json: tuple[Claim, ...]
    sarif: tuple[Claim, ...]
    #: (kind, symbol) of findings about a state both libraries share. They are
    #: listed, and by design leave the verdict alone.
    standing: frozenset[tuple[str, str]] = frozenset()
    #: The decisions of findings folded under another one. The report counts
    #: them (``redundant_count``) and they do weigh in the verdict.
    folded: tuple[str, ...] = ()


def _qualified(declaration: Any) -> str:
    """The scoped name from the structured entity id, not from a spelling."""
    entity = declaration.entity_id
    if entity is None:
        return str(declaration.qualified_name or declaration.name)
    return "::".join([*(s.name for s in entity.scope), entity.leaf_name])


def snapshot_facts(snapshot: AbiSnapshot) -> dict[Key, Value]:
    """The facts of one snapshot that the independent observers also measure.

    Units and keys are the observers' own. A fact the snapshot marks unknown
    is left out, so the comparison sees it as lost rather than as a value.
    """
    out: dict[Key, Value] = {}

    def put(entity: str, aspect: str, value: Value | None, slot: str = "") -> None:
        key = Key(entity, aspect, slot)
        if value is None:
            return
        if out.setdefault(key, value) != value:
            raise ValueError(f"snapshot holds two values for {key}")

    declarations = snapshot.declarations
    for record in declarations.types:
        if record.is_opaque:
            continue
        name = _qualified(record)
        put(name, "record.size", record.size_bits)
        put(name, "record.align", record.alignment_bits)
        for field in record.fields:
            put(name, "field.offset", field.offset_bits, field.name)
            put(name, "field.width", field.bitfield_bits, field.name)
    for enum in declarations.enums:
        for member in enum.members:
            put(_qualified(enum), "enum.value", member.value, member.name)
    for function in declarations.functions:
        if not function.mangled:
            continue
        put(function.mangled, "function.arity", len(function.params))
        put(function.mangled, "function.variadic", function.is_variadic)
        put(function.mangled, "function.return_depth", function.return_pointer_depth)
        for i, param in enumerate(function.params):
            put(function.mangled, "function.param_depth", param.pointer_depth, str(i))
    if snapshot.elf is not None:
        for symbol in snapshot.elf.symbols:
            if symbol.is_default:
                put(symbol.name, "symbol.binding", symbol.binding.value)
                put(symbol.name, "symbol.visibility", symbol.visibility)
                if symbol.sym_type.value in ("object", "tls"):
                    put(symbol.name, "symbol.size", symbol.size * 8)
    return out


def run_phases(
    old: tuple[Path, Sequence[Path]],
    new: tuple[Path, Sequence[Path]],
    store: Path,
) -> Phases:
    """Resolve, store in files under *store*, reload, detect, classify and render one comparison."""
    from abicheck.detector_registry import registry
    from abicheck.serialization import load_snapshot, save_snapshot
    from abicheck.service import (
        CompareRequest,
        InputSpec,
        classify_compare_pair,
        render_output,
        resolve_compare_request,
    )

    request = CompareRequest(
        *(InputSpec(path=so, headers=tuple(headers)) for so, headers in (old, new)),
    )
    with contextlib.redirect_stderr(io.StringIO()):
        pair = resolve_compare_request(request)
    live = (pair.old, pair.new)
    files = (store / "old.abi.json", store / "new.abi.json")
    for snapshot, file in zip(live, files, strict=True):
        save_snapshot(snapshot, file)
    stored = [load_snapshot(file) for file in files]
    registry.ensure_loaded()
    detected = from_changes(registry.run_all(*stored)[0])
    # The detectors may annotate their operands, so classify fresh copies.
    fresh = [load_snapshot(file) for file in files]
    result = classify_compare_pair(
        request, replace(pair, old=fresh[0], new=fresh[1])
    ).diff
    report = to_report(result)
    sarif = json.loads(render_output("sarif", result, fresh[0], fresh[1]))
    return Phases(
        (snapshot_facts(live[0]), snapshot_facts(live[1])),
        (snapshot_facts(stored[0]), snapshot_facts(stored[1])),
        detected,
        from_changes(result.changes),
        Counter((r.kind, r.symbol) for r in result.disposition_ledger),
        str(report["verdict"]),
        int(report["exit"]["code"]),
        from_json(report),
        from_sarif(sarif),
        frozenset(
            (c["kind"], c["symbol"])
            for c in report["changes"]
            if c.get("cross_source_evolution") == "persistent"
        ),
        tuple(
            c.effective_verdict.value
            if c.effective_verdict
            else default_verdict(c.kind.name)
            for c in result.redundant_changes
            if c.cross_source_evolution != "persistent"
        ),
    )


def run_cli(
    old: tuple[Path, Sequence[Path]],
    new: tuple[Path, Sequence[Path]],
    out: Path,
) -> tuple[int, str, tuple[Claim, ...], tuple[Claim, ...]]:
    """``abicheck compare`` as a process: exit code, verdict, JSON and SARIF claims."""
    headers = [
        f"--header={side}={header}"
        for side, (_, items) in (("old", old), ("new", new))
        for header in items
    ]
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            str(old[0]),
            str(new[0]),
            *headers,
            f"--output=json={out}/report.json",
            f"--output=sarif={out}/report.sarif",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if not (out / "report.json").is_file():
        raise ValueError(f"abicheck wrote no report: {done.stderr[-2000:]}")
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    return (
        done.returncode,
        str(report["verdict"]),
        from_json(report),
        from_sarif(json.loads((out / "report.sarif").read_text(encoding="utf-8"))),
    )
