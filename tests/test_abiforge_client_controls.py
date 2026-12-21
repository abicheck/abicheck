# SPDX-License-Identifier: Apache-2.0
"""Five focused consumer effects and the separate false positive denominator."""

from __future__ import annotations

import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from abiforge.model import client_controls as model
from abiforge.model.l2_checklist import targets
from abiforge.model.upgrade_clients import EXPECTED, coverage
from abiforge.operators import matrix
from abiforge.run import client_controls as clients, l2_checklist as runner
from abiforge.run.harness import Built, build_library


def _replays(probe: model.Probe, *, paired: bool = True) -> dict[str, Any]:
    rows = {
        "old": {
            "imports": probe.imports,
            "outputs": {"old": probe.output, "new": probe.output},
        },
        "new": {
            "imports": probe.imports,
            "outputs": {"new": probe.rebuilt or probe.output},
        },
    }
    if paired:
        rows["old"]["outputs"]["control"] = probe.output
        rows["control"] = {
            "imports": probe.imports,
            "outputs": {"old": probe.output, "control": probe.output},
        }
    return rows


def _focused() -> dict[str, dict[str, Any]]:
    rows = {}
    for case, probe in model.PROBES.items():
        receipt: dict[str, Any] = {
            "effect": probe.effect,
            "clients": _replays(probe),
            "controls": {
                direction: {"verdict": "NO_CHANGE"}
                for direction in ("forward", "reverse")
            },
            "rejection": probe.diagnostic,
        }
        if case == model.VERSION:
            receipt["versions"] = {
                "old": ["LIBEDIT_1.0", "LIBEDIT_1.1"],
                "new": ["LIBEDIT_1.0"],
                "control": ["LIBEDIT_1.0", "LIBEDIT_1.1", "LIBEDIT_1.2"],
            }
        if case == model.PIMPL:
            receipt["holders"] = {
                "clients": _replays(model.HOLDERS, paired=False),
                "inline_subjects": ["A"],
            }
        rows[case] = {
            "evidence": {
                "consumer": [{"outcome": "no-break"}],
                "layout_only": False,
                "focused": receipt,
            }
        }
    return rows


def test_public_uses_are_counted_once_and_separate_from_detail_and_overload() -> None:
    rows = _focused()
    assert len(rows) == 5
    assert not rows.keys() & EXPECTED.keys()
    assert rows.keys() <= {f"{t.seed}/{t.edit}" for t in targets().values()}
    summary = model.summary(rows)
    assert summary == {
        "effects": {
            "source-break": 2,
            "unused-version": 1,
            "detail-source-only": 1,
            "rebuild-changed-overload": 1,
        },
        "control_verdicts": {"NO_CHANGE": 10},
        "failed": 0,
        "false_blocks": 0,
        "unrelated_inline_subjects": [],
    }
    for case, outcome in EXPECTED.items():
        rows[case] = {
            "evidence": {
                "consumer": [{"outcome": "no-break"}],
                "layout_only": False,
                "targeted_client": {"outcome": outcome},
            }
        }
    assert coverage(rows)["combined"] == {
        "source-break": 12,
        "binary-break": 9,
        "layout-only": 5,
        "no-break": 3,
    }
    rows[model.ATOMIC]["evidence"]["consumer"].append({"outcome": "binary-break"})
    assert coverage(rows)["combined"]["source-break"] == 11


@pytest.mark.parametrize("kind", ["BREAKING", "API_BREAK"])
def test_blocking_compatible_edits_and_misattribution_are_distinct(kind: str) -> None:
    rows = _focused()
    row = rows[model.PIMPL]["evidence"]["focused"]
    row["holders"]["inline_subjects"] = ["C", "A", "B"]
    row["controls"]["reverse"]["verdict"] = kind
    summary = model.summary(rows)
    assert summary["false_blocks"] == 1
    assert summary["unrelated_inline_subjects"] == ["C", "B"]
    row["holders"]["inline_subjects"] = ["B"]
    with pytest.raises(ValueError, match="inline holder"):
        model.summary(rows)


def test_incomplete_effects_cannot_pass_as_clean_controls() -> None:
    rows = _focused()
    rows[model.PIMPL] = {"error": "compile failed"}
    assert model.summary(rows)["failed"] == 1
    assert model.summary(rows)["control_verdicts"] == {"NO_CHANGE": 8}
    receipt = rows[model.ATOMIC]["evidence"]["focused"]
    receipt["controls"]["forward"]["verdict"] = "REFUSED"
    with pytest.raises(ValueError, match="undecided"):
        model.summary(rows)
    del receipt["controls"]["forward"]
    with pytest.raises(ValueError, match="paired controls"):
        model.summary(rows)


@pytest.mark.parametrize("case", sorted(model.PROBES))
def test_binding_and_rollback_are_required_for_each_witness(case: str) -> None:
    rows = _focused()
    client = rows[case]["evidence"]["focused"]["clients"]["control"]
    client["imports"] = []
    with pytest.raises(ValueError, match="imports"):
        model.summary(rows)
    client["imports"] = model.PROBES[case].imports
    client["outputs"].pop("old")
    with pytest.raises(ValueError, match="replay"):
        model.summary(rows)


@pytest.mark.parametrize("reason", ["false_blocks", "unrelated_inline_subjects"])
def test_strict_exit_keeps_artifact_on_false_positive(
    reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = {
        "counts": {"matched": 5},
        "focused_clients": {
            "false_blocks": int(reason == "false_blocks"),
            "unrelated_inline_subjects": ["B"]
            if reason == "unrelated_inline_subjects"
            else [],
        },
    }

    def audit(root: Path, backend: str, clients_only: bool) -> dict[str, Any]:
        assert root.exists() and backend == "clang" and clients_only
        return report

    monkeypatch.setattr(runner, "audit", audit)
    monkeypatch.setenv(runner.PUBLIC_DUMP_ENV, "1")
    path = tmp_path / "report.json"
    args = ["check", str(path), "--backend", "clang", "--clients-only"]
    monkeypatch.setattr(sys, "argv", args)
    assert runner.main() == 0
    args.append("--strict-clients")
    assert runner.main() == 1
    assert json.loads(path.read_text()) == report


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(t) for t in ("gcc", "g++", "nm", "readelf", "strip")),
    reason="Linux x86-64 with GCC and GNU binutils",
)
@pytest.mark.parametrize("case", sorted(model.PROBES))
def test_frozen_and_rebuilt_clients_against_stripped_providers(
    tmp_path: Path, case: str
) -> None:
    op, seed = next((op, s) for op, s in matrix() if f"{s.name}/{op.name}" == case)
    cfg = runner._config(seed.lang, "castxml")
    sides = {}
    for name, patch in (
        ("old", None),
        ("new", op.edit(seed.roles)),
        ("control", model.control(case, seed)),
    ):
        lib = build_library(seed, cfg, tmp_path / name, patch)
        sides[name] = Built(lib.dir, lib.so, lib.header, None)
    probe = model.PROBES[case]
    if case == model.VERSION:
        assert clients._versions(sides)["new"] == ["LIBEDIT_1.0"]
    if probe.rejected:
        for name in ("old", "control"):
            assert clients._compile(sides[name], seed.lang, probe.rejected) == ""
        assert probe.diagnostic in clients._compile(
            sides["new"], seed.lang, probe.rejected, reject=probe.diagnostic
        )
        assert clients._compile(sides["new"], seed.lang, probe.adapted) == ""
    replay = clients._replay(tmp_path, probe, seed.lang, sides)
    assert replay["old"]["outputs"] == dict.fromkeys(sides, probe.output)
    assert replay["control"]["outputs"] == {
        "control": probe.output,
        "old": probe.output,
    }
    assert (replay["new"]["outputs"]["new"] != probe.output) == (case == model.OPAQUE)


def test_an_old_call_succeeding_cannot_replace_the_recompiled_overload() -> None:
    rows = _focused()
    receipt = rows[model.OPAQUE]["evidence"]["focused"]
    receipt["clients"]["new"]["outputs"]["new"] = "0 1"
    with pytest.raises(ValueError, match="unexpected new client replay"):
        model.summary(rows)


def test_a_bad_header_is_not_rejection_of_a_typed_use() -> None:
    rows = _focused()
    rows[model.CONST]["evidence"]["focused"]["rejection"] = (
        "header.h: missing declaration"
    )
    with pytest.raises(ValueError, match="unrelated compile failure"):
        model.summary(rows)
