# SPDX-License-Identifier: Apache-2.0
"""Audit all Linux x86-64 B+H diagnostics with stripped public contracts."""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from abiforge.checkers.abicheck import PUBLIC_DUMP_ENV, verify_release_evidence
from abiforge.checkers.kind_catalog import default_verdict
from abiforge.model.config import STANDARD_BY_NAME, Config
from abiforge.model.l2_catalog import (
    ALTERNATIVES,
    BINARY_TRIALS,
    CASTXML_GAPS,
    GAPS,
    LIMITS,
    REGISTRY,
    SURFACE,
    assess,
    counts,
    inventory,
    subject_for,
)
from abiforge.model.l2_checklist import Observation, Target, alternatives, targets
from abiforge.model.l2_header_trials import TRIALS
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed
from abiforge.operators import matrix
from abiforge.run import l2_checklist, l2_destructor_trial, l2_header_trials
from abiforge.run.cells import CellContext, run_cell
from abiforge.run.harness import abicheck_judgement, build, label_toolchain
from abiforge.run.l2_checklist import _config, _observe, _record

# The short PR run crosses language, evidence, release impact and oracle
# boundaries. Only an actual run can give any kind detection credit.
SAMPLE = frozenset(
    {
        "FUNC_ADDED",
        "PUBLIC_SURFACE_GREW",
        "SONAME_BUMP_RECOMMENDED",
        "FIELD_RENAMED",
        "PARAM_RENAMED",
        "FIELD_ACCESS_WIDENED",
        "FUNC_CONSTEXPR_REMOVED",
        "PUBLIC_MACRO_REMOVED",
        "PUBLIC_MACRO_VALUE_CHANGED",
        "DEDUCTION_GUIDE_SET_CHANGED",
        "SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED",
    }
)
# Three selected edits lose their trigger under -O2. Keep the providers
# stripped and report the exact build, even for these -O0 witnesses.
_O0 = {
    "stack_protector_dropped",
    "glibc_older_version_required",
    "std_template_instance_exported",
}
_STD = {
    "concept_constraint_added": "c++20",
    "concept_constraint_relaxed": "c++20",
    "constinit_lost_for_dynamic_initializer": "c++20",
    "cxx_constexpr_became_consteval": "c++20",
    "func_exception_spec_widened": "c++11",
}


@lru_cache(maxsize=4)
def _base(lang: str, backend: str) -> Config:
    return _config(lang, backend)


def _cet(op: EditOp, seed: Seed) -> tuple[EditOp, Seed]:
    """Exercise both directions without assuming the distro's CET default.

    Use an isolated old-side cache key. An enabled baseline must also undo
    the forced linker notes on the new side when disabling protection.
    """
    if op.name not in {"cet_enabled", "cet_disabled"}:
        return op, seed
    enabled = op.name == "cet_disabled"
    cflags = "-fstack-protector-strong -fcf-protection=" + (
        "full" if enabled else "none"
    )
    ldflags = seed.roles["build.ldflags"]
    baseline = replace(
        seed,
        roles={
            **seed.roles,
            "build.cflags": (cflags, ""),
            "build.ldflags": (ldflags[0] + " -Wl,-z,ibt,-z,shstk", "")
            if enabled
            else ldflags,
        },
    )
    candidate = replace(op, default_macro=None)
    if enabled:
        candidate = replace(
            candidate,
            roles=(*op.roles, "build.ldflags"),
            edit=lambda roles: {**op.edit(roles), "build.ldflags": ldflags},
        )
    return candidate, baseline


def _profile(lang: str, edit: str, backend: str) -> Config:
    cfg = _base(lang, backend)
    if edit in _O0:
        cfg = replace(cfg, flags=replace(cfg.flags, opt="O0"))
    if edit in _STD:
        cfg = replace(cfg, std=STANDARD_BY_NAME[_STD[edit]])
    if edit == "rebuild_against_libcxx":
        cfg = replace(cfg, producer=label_toolchain("clang"))
    return cfg


def _expect(op: EditOp, seed: Seed, cfg: Config, kinds: set[str]) -> None:
    if any(
        c.evidence_set.atoms != {"B", "H"} or c.follow_deps
        for c in (cfg, op.new_side_config(cfg))
    ):
        raise ValueError(f"unexpected evidence for {op.name}")
    if reason := op.requires(cfg):
        raise ValueError(f"invalid profile for {op.name}: {reason}")
    exp = op.expect(cfg)
    required = exp.expected | {
        k for group in exp.any_of if len(group) == 1 for k in group
    }
    if lost := (kinds & REGISTRY.keys()) - required:
        raise ValueError(f"{seed.name}/{op.name} no longer requires {sorted(lost)}")


class _Unavailable(Exception):
    """A toolchain capability probe failed before the library was built."""


def _operator(
    op: EditOp,
    seed: Seed,
    cfg: Config,
    ctx: CellContext,
    controls: dict[tuple[Path, str | None], Observation],
) -> tuple[Observation, Observation, dict[str, Any]]:
    if op.name in {"cet_enabled", "cet_disabled"}:
        ctx = CellContext.at(ctx.root / op.name)
    op, seed = _cet(op, seed)
    result = run_cell(op, seed, cfg, ctx)
    if result.status == "unavailable":
        raise _Unavailable(result.reason)
    if result.status != "ran" or not result.expectation:
        raise ValueError(result.describe())
    if (
        not result.exec_truth
        or not result.exec_truth.available
        or not any(p.status == "ran" for p in result.pairs)
    ):
        raise ValueError(f"no runnable consumer for {op.name}")
    old = ctx.cache.get(seed, cfg)
    new = ctx.new_cache.get(op, seed, cfg)
    for side in (old, new):
        verify_release_evidence(cast(Any, side.snapshot), cfg.header_backend)
    key = (old.dir, op.contract)
    if key not in controls:
        private = replace(
            seed,
            source_template=(
                *seed.source_template,
                "__attribute__((used)) static int l2_private(void){return 17;}",
            ),
        )
        control = build(private, cfg, ctx.root / f"private-{len(controls)}")
        if (
            old.header.read_bytes() != control.header.read_bytes()
            or old.so.read_bytes() == control.so.read_bytes()
        ):
            raise ValueError(f"invalid private rebuild of {seed.name}")
        verify_release_evidence(cast(Any, control.snapshot), cfg.header_backend)
        controls[key] = _observe(abicheck_judgement(old, control, op.contract))
    return (
        _observe(result),
        controls[key],
        {
            "build": cfg.build_id,
            "baseline_cflags": seed.build_args().cflags,
            "baseline_ldflags": seed.build_args().ldflags,
            "contract": op.contract,
            "expectation": op.why,
            "verdict_min": result.expectation.verdict_min,
            "verdict_max": result.expectation.verdict_max,
            "classification": result.cls,
            "problems": list(result.reconciled.problems) if result.reconciled else [],
            "known": result.known is not None,
            "consumer": result.pair_rows(),
        },
    )


def _plan(
    backend: str, entries: dict[str, Target | None]
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], set[str]]]:
    cases = {(seed.name, op.name): (op, seed) for op, seed in matrix()}
    rows: dict[str, dict[str, Any]] = {}
    grouped: dict[tuple[str, str], set[str]] = {}
    checklist = targets()
    for k, target in sorted(entries.items()):
        rows[k] = {"impact": default_verdict(k), "status": "not-run"}
        if target is None:
            rows[k].update(status="scope-limit", reason=LIMITS[k])
            continue
        rows[k].update(
            case=f"{target.seed}/{target.edit}", symbol=subject_for(target, backend)
        )
        if k not in checklist:
            grouped.setdefault((target.seed, target.edit), set()).add(k)
    for pair, kinds in grouped.items():
        if pair[0] in {"header", "binary"}:
            continue
        op, seed = cases[pair]
        cfg = _profile(seed.lang, op.name, backend)
        _expect(op, seed, cfg, kinds)
        for kind in kinds:
            rows[kind]["build"] = cfg.build_id
    return rows, grouped


def audit(root: Path, backend: str, mode: str) -> dict[str, Any]:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise RuntimeError("requires Linux x86-64")
    _base.cache_clear()
    entries = inventory(_base("c", backend), _base("c++", backend))
    rows, grouped = _plan(backend, entries)
    experiments: dict[str, Any] = {}
    if mode == "full":
        checklist = l2_checklist.audit(root / "breaking", backend)
        for kind, diagnosis in checklist["diagnostics"].items():
            rows[kind].update(diagnosis)
            rows[kind]["case"] = "breaking/" + diagnosis["case"]
        experiments.update(
            {
                "breaking/" + case: data
                for case, data in checklist["experiments"].items()
            }
        )
    ctx = CellContext.at(root / "extension")
    controls: dict[tuple[Path, str | None], Observation] = {}
    cases = {(seed.name, op.name): (op, seed) for op, seed in matrix()}
    for pair, kinds in sorted(grouped.items()):
        if mode == "plan" or (mode == "sample" and not SAMPLE.intersection(kinds)):
            continue
        name, edit = pair
        case = f"{name}/{edit}"
        try:
            if name == "header":
                positive, control, evidence = l2_header_trials.replay(
                    root / edit, edit, backend
                )
            elif name == "binary":
                positive, control, evidence = l2_destructor_trial.replay(
                    root / edit, backend
                )
            else:
                op, seed = cases[pair]
                cfg = _profile(seed.lang, op.name, backend)
                positive, control, evidence = _operator(op, seed, cfg, ctx, controls)
            experiments[case] = {
                "positive": _record(positive),
                "control": _record(control),
                "evidence": evidence,
            }
            for kind in kinds:
                status, reason = assess(kind, rows[kind]["symbol"], positive, control)
                if name not in {"header", "binary"} and (
                    evidence["classification"] not in {"agree", "non-observable"}
                    or evidence["known"]
                ):
                    status, reason = "failed", f"operator: {evidence['classification']}"
                rows[kind].update(status=status, reason=reason)
                if status == "alternative":
                    rows[kind]["observed"] = reason
        except Exception as exc:
            # Preserve all other obligations and diagnostics in a failed run.
            error = f"{type(exc).__name__}: {exc}"
            experiments[case] = {"error": error}
            for kind in kinds:
                status = "unavailable" if isinstance(exc, _Unavailable) else "failed"
                rows[kind].update(status=status, reason=error)
    return {
        "backend": backend,
        "profile": "B+H",
        "target": "linux-x86_64",
        "mode": mode,
        "counts": counts(rows),
        "diagnostics": rows,
        "experiments": experiments,
    }


def errors(report: dict[str, Any], *, require_libcxx: bool = False) -> list[str]:
    """Fail closed on missing outcomes, regressions, or a shrunken plan."""
    rows = report["diagnostics"]
    checklist = targets()
    extended = {**REGISTRY, **SURFACE, **BINARY_TRIALS}
    expected = set(checklist) | extended.keys() | TRIALS.keys() | LIMITS.keys()
    if expected != rows.keys():
        return [f"catalog drift: {sorted(expected ^ rows.keys())}"]
    mode = report["mode"]
    if mode not in {"plan", "sample", "extended", "full"}:
        return [f"invalid mode {mode}"]
    backend = report["backend"]
    allowed_gaps = GAPS | (CASTXML_GAPS if backend == "castxml" else set())
    related = set(alternatives(backend)) | ALTERNATIVES.keys()
    cases = {(t.seed, t.edit) for k, t in extended.items() if k in SAMPLE}
    selected = SAMPLE | {k for k, t in extended.items() if (t.seed, t.edit) in cases}
    problems = []
    for k, row in sorted(rows.items()):
        if k in LIMITS:
            allowed = {"scope-limit"}
        elif (
            mode == "plan"
            or (mode == "sample" and k not in selected)
            or (mode != "full" and k in checklist)
        ):
            allowed = {"not-run"}
        else:
            allowed = {"matched"}
            if k in related:
                allowed.add("alternative")
            if k in allowed_gaps:
                allowed.add("missing")
            if k == "STDLIB_IMPLEMENTATION_CHANGED" and not require_libcxx:
                allowed.add("unavailable")
            if k == "IMPORTED_SYMBOL_UNPROVIDED":
                allowed = {"dependency-closure"}
            if row["case"] not in report["experiments"]:
                problems.append(f"{k}: no experiment")
        if row["status"] not in allowed:
            problems.append(f"{k}: {row['status']} {row.get('reason', '')}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", required=True, choices=("castxml", "clang"))
    parser.add_argument(
        "--mode", choices=("plan", "sample", "extended", "full"), default="full"
    )
    parser.add_argument(
        "--require-libcxx",
        action="store_true",
        help="fail if the libstdc++ to libc++ experiment cannot run",
    )
    args = parser.parse_args()
    os.environ[PUBLIC_DUMP_ENV] = "1"
    with tempfile.TemporaryDirectory() as temp:
        report = audit(Path(temp), args.backend, args.mode)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(args.backend, args.mode, report["counts"])
    failures = errors(report, require_libcxx=args.require_libcxx)
    for failure in failures:
        print(failure)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
