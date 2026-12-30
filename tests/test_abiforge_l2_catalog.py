# SPDX-License-Identifier: Apache-2.0
"""A kind observed on another symbol or only in the control earns no credit."""

from __future__ import annotations

import platform
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.checkers.abicheck import PUBLIC_DUMP_ENV
from abiforge.checkers.kind_catalog import default_verdict
from abiforge.model import l2_catalog as model
from abiforge.model.config import Config, Toolchain, default_config
from abiforge.model.finding import Finding
from abiforge.model.l2_checklist import Observation, targets
from abiforge.model.l2_header_trials import TRIALS
from abiforge.operators import matrix
from abiforge.run import l2_catalog as runner, l2_destructor_trial, l2_header_trials

CLEAN = Observation("NO_CHANGE", ())


def _profile(lang: str, backend: str = "castxml") -> Config:
    tc = Toolchain("gcc", 14, "gcc", "g++")
    return replace(
        default_config(lang, tc),
        flags=replace(default_config(lang, tc).flags, opt="O2"),
        platform=("linux", "elf"),
        stripped=True,
        header_backend=backend,
    )


def test_inventory_and_observable_denominator(monkeypatch: pytest.MonkeyPatch) -> None:
    c, cpp = _profile("c"), _profile("c++")
    entries = model.inventory(c, cpp)
    assert Counter(map(default_verdict, entries)) == {
        "BREAKING": 102,
        "API_BREAK": 54,
        "COMPATIBLE": 80,
        "COMPATIBLE_WITH_RISK": 85,
    }
    assert len(model.REGISTRY) == 184
    assert len(TRIALS) == 25
    assert len(model.SURFACE) == 3
    assert len(model.LIMITS) == 5
    assert all(v is None or v.symbol for v in entries.values())
    with pytest.raises(ValueError, match="stripped"):
        model.inventory(replace(c, build_data=True), cpp)
    with pytest.raises(ValueError, match="stripped"):
        model.inventory(c, replace(cpp, stripped=False))
    monkeypatch.setitem(model.LIMITS, "FUNC_ADDED", "not supported")
    with pytest.raises(ValueError, match="repeated.*FUNC_ADDED"):
        model.inventory(c, cpp)
    monkeypatch.delitem(model.LIMITS, "FUNC_ADDED")
    monkeypatch.delitem(model.REGISTRY, "FIELD_RENAMED")
    with pytest.raises(ValueError, match="missing.*FIELD_RENAMED"):
        model.inventory(c, cpp)


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(runner, "_config", _profile)
    monkeypatch.setattr(
        runner, "label_toolchain", lambda _: Toolchain("clang", 19, "clang", "clang++")
    )
    yield
    runner._base.cache_clear()


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_build_free_plan_validates_all_pairs(
    tmp_path: Path, offline: None, backend: str
) -> None:
    report = runner.audit(tmp_path, backend, "plan")
    rows = report["diagnostics"]
    assert report["experiments"] == {}
    assert Counter(r["status"] for r in rows.values()) == {
        "not-run": 316,
        "scope-limit": 5,
    }
    assert not runner.errors(report)
    assert {k for k, row in rows.items() if "O0" in row.get("build", "")} == {
        "STACK_CANARY_REMOVED",
        "SYMBOL_VERSION_REQUIRED_ADDED_COMPAT",
        "SYMBOL_LEAKED_FROM_DEPENDENCY_CHANGED",
    }
    assert rows["CTOR_EXPLICIT_ADDED"]["symbol"] == (
        "__abicheck_ctor__Gadget(long int)"
        if backend == "castxml"
        else "_ZN6GadgetC1El"
    )
    if backend == "clang":
        assert rows["CTOR_EXPLICIT_REMOVED"]["symbol"] == "_ZN6WidgetC1Ei"
        for kind in ("CTOR_OVERLOAD_AMBIGUITY_RISK", "OVERLOAD_AMBIGUITY_INTRODUCED"):
            assert rows[kind]["symbol"] == "_ZN2COC1El"
    ops = {(s.name, o.name): (o, s) for o, s in matrix()}
    for k, t in model.REGISTRY.items():
        op, seed = ops[t.seed, t.edit]
        cfg = runner._profile(seed.lang, t.edit, backend)
        for side in (cfg, op.new_side_config(cfg)):
            assert side.evidence_set.atoms == {"B", "H"} and not side.follow_deps
        exp = op.expect(cfg)
        assert k in exp.expected or frozenset({k}) in exp.any_of
    del rows["FUNC_ADDED"]
    assert runner.errors(report)


def test_symmetric_distro_independent_cet() -> None:
    observed = {}
    for op, seed in matrix():
        if op.name not in {"cet_disabled", "cet_enabled"} or seed.name != "c_elf":
            continue
        selected, baseline = runner._cet(op, seed)
        assert selected.default_macro is None
        old, new = (
            baseline.build_args(),
            baseline.build_args(selected.edit(baseline.roles)),
        )
        observed[op.name] = old, new
    off, on = observed["cet_enabled"]
    assert observed["cet_disabled"] == (on, off)
    assert "-fcf-protection=full" in on.cflags and "-Wl,-z,ibt,-z,shstk" in on.ldflags
    assert (
        "-fcf-protection=none" in off.cflags
        and "-Wl,-z,ibt,-z,shstk" not in off.ldflags
    )


@pytest.mark.parametrize(
    ("kind", "symbol", "impact"),
    [
        ("FUNC_ADDED", "add3", "COMPATIBLE"),
        ("PARAM_RENAMED", "add_ints", "COMPATIBLE_WITH_RISK"),
        ("FUNC_CONSTEXPR_REMOVED", "_Z4cubei", "API_BREAK"),
        (
            "SYMBOL_LEAKED_FROM_DEPENDENCY_CHANGED",
            "_ZNSt6vectorIiSaIiEED1Ev",
            "COMPATIBLE",
        ),
        ("CPU_DISPATCH_ISA_DROPPED", "<isa:avx2>", "BREAKING"),
    ],
)
def test_attribution_and_impact(kind: str, symbol: str, impact: str) -> None:
    target = Finding(kind, symbol, impact=impact)
    hit = Observation(impact, (target,))
    assert model.assess(kind, symbol, hit, CLEAN) == ("matched", "")
    assert model.assess(kind, symbol, CLEAN, CLEAN)[0] == "missing"
    for malformed in (replace(target, symbol="other"), replace(target, impact=None)):
        assert (
            model.assess(kind, symbol, Observation(impact, (malformed,)), CLEAN)[0]
            == "failed"
        )
    for control in (
        hit,
        Observation("API_BREAK", ()),
        Observation(
            "NO_CHANGE", (Finding("FUNC_REMOVED", "other", impact="BREAKING"),)
        ),
    ):
        assert model.assess(kind, symbol, hit, control)[0] == "failed"


def test_recurrent_background_warning_and_alternative() -> None:
    k = "PUBLIC_NOT_EXPORTED"
    warning = Finding(k, "late_f", impact="COMPATIBLE_WITH_RISK")
    baseline = Observation("COMPATIBLE_WITH_RISK", (warning,))
    hit = Observation(
        baseline.verdict, (warning, replace(warning, symbol="edit_missing"))
    )
    assert model.assess(k, "edit_missing", hit, baseline) == ("matched", "")
    assert model.assess(k, "edit_missing", baseline, baseline)[0] == "failed"
    alternative = Observation(
        "API_BREAK", (Finding("CONSTANT_CHANGED", "limit", impact="API_BREAK"),)
    )
    assert model.assess("CONSTEXPR_VALUE_CHANGED", "limit", alternative, CLEAN) == (
        "alternative",
        "CONSTANT_CHANGED",
    )
    assert (
        model.assess("CONSTEXPR_VALUE_CHANGED", "other", alternative, CLEAN)[0]
        == "failed"
    )


def test_experiment_errors_survive_and_missing_is_gated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, offline: None
) -> None:
    def broken(*args: Any) -> None:
        raise RuntimeError("missing compiler")

    monkeypatch.setattr(runner, "_operator", broken)
    monkeypatch.setattr(l2_header_trials, "replay", broken)
    monkeypatch.setattr(l2_destructor_trial, "replay", broken)
    report = runner.audit(tmp_path, "castxml", "sample")
    rows = report["diagnostics"]
    assert {k for k, r in rows.items() if r["status"] == "failed"} == runner.SAMPLE
    assert len(runner.errors(report)) == len(runner.SAMPLE)
    assert all(
        "missing compiler" in ex["error"] for ex in report["experiments"].values()
    )
    for k in runner.SAMPLE:
        rows[k]["status"] = "missing"
    assert len(runner.errors(report)) == len(runner.SAMPLE)
    assert all(rows[k]["status"] == "not-run" for k in targets())


def test_extended_gate_keeps_known_gaps_visible(tmp_path: Path, offline: None) -> None:
    report = runner.audit(tmp_path, "clang", "plan")
    report["mode"] = "extended"
    rows = report["diagnostics"]
    for k in (
        model.REGISTRY.keys()
        | model.SURFACE.keys()
        | model.BINARY_TRIALS.keys()
        | TRIALS.keys()
    ):
        rows[k]["status"] = "matched"
        report["experiments"][rows[k]["case"]] = {}
    rows["STDLIB_IMPLEMENTATION_CHANGED"]["status"] = "unavailable"
    rows["TEMPLATE_BODY_CHANGED"]["status"] = "missing"
    assert not runner.errors(report)
    assert len(runner.errors(report, require_libcxx=True)) == 1
    for backend in ("castxml", "clang"):
        report["backend"] = backend
        for k in (
            "PUBLIC_MACRO_REMOVED",
            "PUBLIC_MACRO_VALUE_CHANGED",
            "CTOR_EXPLICIT_CONDITION_CHANGED",
            "CLASS_TEMPLATE_FRIEND_REMOVED",
        ):
            rows[k]["status"] = "missing"
            assert len(runner.errors(report)) == 1, (backend, k)
            rows[k]["status"] = "matched"
    rows["UNINSTANTIATED_TEMPLATE_REMOVED"]["status"] = "missing"
    assert len(runner.errors(report)) == 1
    report["backend"] = "castxml"
    assert not runner.errors(report)
    report["mode"] = "full"
    assert runner.errors(report)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64"),
    reason="Linux x86-64",
)
@pytest.mark.parametrize(
    ("backend", "kind"),
    [("castxml", "FUNC_CONSTEXPR_REMOVED"), ("clang", "FIELD_ACCESS_WIDENED")],
)
def test_rebuilt_client_and_private_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, kind: str
) -> None:
    monkeypatch.setenv(PUBLIC_DUMP_ENV, "1")
    positive, control, facts = l2_header_trials.replay(tmp_path, kind, backend)
    trial = TRIALS[kind]
    assert model.assess(kind, trial.symbol, positive, control) == ("matched", "")
    assert facts["rebuilt_clients"] == {
        "old": trial.old,
        "new": trial.new,
        "control": trial.old,
    }
    assert "headers.stripped" in facts["build"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64"),
    reason="Linux x86-64",
)
def test_secondary_destructor_calibration(tmp_path: Path, backend: str) -> None:
    if not which(backend) or not which("g++"):
        pytest.skip(f"requires GCC and {backend}")
    positive, control, facts = l2_destructor_trial.replay(tmp_path / "trial", backend)
    kind = "SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED"
    assert model.assess(kind, "_ZTV1D", positive, control) == ("matched", "")
    traces = facts["trace"]
    assert traces["new"][0] != traces["old"][0]
    assert traces["new"][1:] == traces["old"][1:]
    assert traces["control"] == traces["old"]
