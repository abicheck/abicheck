# SPDX-License-Identifier: Apache-2.0
"""Audit the Linux L2 diagnostic checklist on real old/new DSOs and controls."""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast

from abiforge.checkers.abicheck import PUBLIC_DUMP_ENV, verify_release_evidence
from abiforge.checkers.protocol import Judgement
from abiforge.model.client_controls import PROBES, summary
from abiforge.model.config import STANDARD_BY_NAME, Config, default_config
from abiforge.model.l2_checklist import (
    Observation,
    alternatives,
    assess,
    check_inventory,
    targets,
)
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed
from abiforge.model.upgrade_clients import EXPECTED, coverage
from abiforge.operators import matrix
from abiforge.run import (
    client_controls,
    l2_checklist_deps,
    l2_checklist_elf,
    upgrade_c,
    upgrade_cpp,
)
from abiforge.run.cells import CellContext, CellResult, run_cell
from abiforge.run.harness import abicheck_judgement, build, label_toolchain


#: The language standard an edit needs, where the default one has no such syntax.
_STD = {
    "field_became_bit_int": "c23",
    "char_param_became_char8": "c++20",
    "constinit_lost_for_dynamic_initializer": "c++20",
}


def _config(lang: str, backend: str, edit: str = "") -> Config:
    compiler = "clang" if edit == "field_became_bit_int" else "gcc"
    cfg = default_config(lang, label_toolchain(compiler))
    std = _STD.get(edit)
    return replace(
        cfg,
        header_backend=backend,
        stripped=True,
        flags=replace(cfg.flags, opt="O2"),
        std=STANDARD_BY_NAME[std] if std else cfg.std,
        follow_deps=edit == "import_left_unprovided",
    )


def _observe(result: CellResult | Judgement) -> Observation:
    return Observation(result.verdict, result.findings)


def _record(result: Observation) -> dict[str, Any]:
    return {
        "verdict": result.verdict,
        "findings": sorted(result.identities),
        "details": [asdict(f) for f in result.findings],
    }


def _registry_pair(
    op: EditOp,
    seed: Seed,
    backend: str,
    ctx: CellContext,
    controls: dict[tuple[Path, str | None], Observation],
) -> tuple[Observation, Observation, dict[str, Any]]:
    cfg = _config(seed.lang, backend, op.name)
    if any(c.evidence_set.atoms != {"B", "H"} for c in (cfg, op.new_side_config(cfg))):
        raise ValueError(f"asymmetric or non-L2 input for {op.name}")
    result = run_cell(op, seed, cfg, ctx)
    if result.cls not in {"agree", "non-observable"} or result.known is not None:
        raise ValueError(result.describe())
    truth = result.exec_truth
    if (
        not truth
        or not truth.available
        or not any(p.status == "ran" for p in truth.pairs)
    ):
        raise ValueError(f"no runnable consumer for {op.name}")
    old = ctx.cache.get(seed, cfg)
    new = ctx.new_cache.get(op, seed, cfg)
    for built in (old, new):
        verify_release_evidence(cast(Any, built.snapshot), backend)
    supplemental: dict[str, Any] = {}
    case = f"{seed.name}/{op.name}"
    if case in PROBES:
        supplemental["focused"] = client_controls.witness(
            case, seed, cfg, old, new, ctx.root / "focused" / op.name, op.contract
        )
    if case in EXPECTED:
        directory = ctx.root / "supplemental" / op.name
        directory.mkdir(parents=True)
        client = upgrade_c if seed.lang == "c" else upgrade_cpp
        receipt = client.witness(op.name, old, new, directory)
        if receipt["outcome"] != EXPECTED[case]:
            raise ValueError(f"unexpected client outcome for {case}: {receipt}")
        supplemental["targeted_client"] = receipt
    # Share a compatible rebuild only for the same baseline and contract.
    key = (old.dir, op.contract)
    if key not in controls:
        private = replace(
            seed,
            source_template=(
                *seed.source_template,
                "__attribute__((used)) static int checklist_private(void) { return 9; }",
            ),
        )
        control = build(private, cfg, ctx.root / f"control-{len(controls)}")
        if (
            old.header.read_bytes() != control.header.read_bytes()
            or old.so.read_bytes() == control.so.read_bytes()
        ):
            raise ValueError(f"invalid private rebuild of {seed.name}")
        verify_release_evidence(cast(Any, control.snapshot), backend)
        controls[key] = _observe(abicheck_judgement(old, control, op.contract))
    return (
        _observe(result),
        controls[key],
        {
            **supplemental,
            "build": cfg.build_id,
            "follow_deps": cfg.follow_deps,
            "expectation": op.why,
            "classification": result.cls,
            "consumer": result.pair_rows(),
            "layout_only": truth.layout_only,
        },
    )


def _progress(rows: dict[str, dict[str, Any]]) -> dict[str, int]:
    expected = targets().keys()
    if rows.keys() != expected:
        raise ValueError(
            f"missing or unexpected checklist entries: {sorted(expected ^ rows.keys())}"
        )
    return dict(Counter(row["status"] for row in rows.values()))


def audit(root: Path, backend: str, *, clients_only: bool = False) -> dict[str, Any]:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise RuntimeError("requires Linux x86-64")
    check_inventory(_config("c", backend), _config("c++", backend))
    cases = {(seed.name, op.name): (op, seed) for op, seed in matrix()}
    plan = targets()
    ctx = CellContext.at(root)
    controls: dict[tuple[Path, str | None], Observation] = {}
    rows: dict[str, dict[str, Any]] = {}
    experiments: dict[str, dict[str, Any]] = {}
    related = alternatives(backend)
    for seed_name, edit in sorted({(t.seed, t.edit) for t in plan.values()}):
        case = f"{seed_name}/{edit}"
        if clients_only and case not in PROBES:
            continue
        selected = {
            k: t for k, t in plan.items() if (t.seed, t.edit) == (seed_name, edit)
        }
        try:
            if seed_name == "elf":
                change, negative, facts = l2_checklist_elf.replay(
                    root / edit, edit, backend
                )
                positive, control = _observe(change), _observe(negative)
                evidence: dict[str, Any] = {"elf": facts}
            else:
                op, seed = cases[seed_name, edit]
                positive, control, evidence = _registry_pair(
                    op, seed, backend, ctx, controls
                )
                if edit == "import_left_unprovided":
                    evidence["closure_replay"] = l2_checklist_deps.replay(
                        root / edit, op, seed, _config(seed.lang, backend, edit)
                    )
        except Exception as exc:
            # Preserve the rest of the denominator and fail the job after
            # writing its diagnostic artifact, including any failed builds.
            experiments[case] = {"error": f"{type(exc).__name__}: {exc}"}
            for kind in selected:
                rows[kind] = {
                    "case": case,
                    "status": "failed",
                    "reason": "experiment failed",
                }
            continue
        experiments[case] = {
            "evidence": evidence,
            "positive": _record(positive),
            "control": _record(control),
        }
        for kind, target in selected.items():
            status, reason = assess(kind, backend, positive, control)
            rows[kind] = {
                "case": case,
                "symbol": target.symbol,
                "status": status,
                "reason": reason,
            }
            if status == "alternative":
                rows[kind]["observed"] = related[kind].kind
    focused = summary(experiments)
    return {
        "backend": backend,
        "target": platform.machine(),
        "profile": "B+H",
        "scope": "focused" if clients_only else "full",
        "counts": dict(Counter(r["status"] for r in rows.values()))
        if clients_only
        else _progress(rows),
        "focused_clients": focused,
        **({} if clients_only else {"client_coverage": coverage(experiments)}),
        "diagnostics": rows,
        "experiments": experiments,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument(
        "--clients-only",
        action="store_true",
        help="Run just the five focused client cases.",
    )
    parser.add_argument(
        "--strict-clients",
        action="store_true",
        help="Fail on a blocking compatible control or a spurious inline subject.",
    )
    args = parser.parse_args()
    os.environ[PUBLIC_DUMP_ENV] = "1"
    with tempfile.TemporaryDirectory() as temp:
        report = audit(Path(temp), args.backend, clients_only=args.clients_only)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    focused = report["focused_clients"]
    print(args.backend, report["counts"], report.get("client_coverage", {}), focused)
    noise = focused["false_blocks"] or focused["unrelated_inline_subjects"]
    return int(bool(report["counts"].get("failed") or (args.strict_clients and noise)))


if __name__ == "__main__":
    raise SystemExit(main())
