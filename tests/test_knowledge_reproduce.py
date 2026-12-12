# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The pinned re-run of the knowledge witness receipt (ADR-098 D8).

The lock must pin exactly the compilers the receipt ran, at the package
versions the receipt's own version banners name; the workflow must run the
lock's image; and ``verify`` must fail on every way a compiler can disagree
with the receipt. Oracles are the committed receipt and workflow files, not
the module under test.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from abiforge.run import knowledge_reproduce, knowledge_witness
from tests import _yaml_fast

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = json.loads(
    (ROOT / "abiforge/receipts/knowledge/receipt.json").read_text(encoding="utf-8")
)
LOCK = json.loads(
    (ROOT / "abiforge/receipts/knowledge/toolchains.lock.json").read_text(
        encoding="utf-8"
    )
)
WORKFLOW = _yaml_fast.safe_load(
    (ROOT / ".github/workflows/knowledge-witness.yml").read_text(encoding="utf-8")
)


def test_the_lock_pins_exactly_the_receipts_toolchains():
    assert set(LOCK["toolchains"]) == set(RECEIPT["toolchains"])


@pytest.mark.parametrize("key", sorted(RECEIPT["toolchains"]))
def test_each_pin_is_the_version_its_receipt_banner_names(key):
    entry = LOCK["toolchains"][key]
    family, major = re.fullmatch(r"([a-z]+)(\d+)", key).groups()
    assert entry["family"] == family
    assert entry["cc"].endswith(f"-{major}") and entry["cxx"].endswith(f"-{major}")
    banner = RECEIPT["toolchains"][key]
    for version in entry["packages"].values():
        upstream = version.split(":", 1)[-1].split("-", 1)[0]
        assert upstream in banner, (version, banner)


def test_the_lock_pins_an_image_digest_and_a_snapshot():
    assert re.fullmatch(r"[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}", LOCK["image"])
    assert re.fullmatch(r"\d{8}T\d{6}Z", LOCK["apt_snapshot"])


def test_the_workflow_runs_the_locked_image_over_the_lock_matrix():
    jobs = WORKFLOW["jobs"]
    assert jobs["reproduce"]["container"] == LOCK["image"]
    plan_steps = " ".join(s.get("run", "") for s in jobs["plan"]["steps"])
    assert "knowledge_reproduce matrix" in plan_steps
    verify_steps = " ".join(s.get("run", "") for s in jobs["reproduce"]["steps"])
    assert "knowledge_reproduce verify" in verify_steps
    assert "apt_snapshot" in plan_steps


def test_the_matrix_installs_every_pinned_package():
    entries = {
        e["toolchain"]: e["packages"]
        for e in knowledge_reproduce.matrix(LOCK)["include"]
    }
    assert set(entries) == set(LOCK["toolchains"])
    for key, packages in entries.items():
        assert set(packages.split()) == {
            f"{n}={v}" for n, v in LOCK["toolchains"][key]["packages"].items()
        }


# --- verify: every way a compiler can disagree with the receipt -------------

_KEY = "gcc12"
_BANNER = "gcc-12 (Ubuntu 12.4.0) 12.4.0"
_LOCK = {
    "toolchains": {
        _KEY: {"family": "gcc", "cc": "gcc-12", "cxx": "g++-12", "packages": {}}
    }
}


def _obs(probe: str, changed: bool, size: int = 5) -> dict:
    return {
        "probe": probe,
        "family": "gcc",
        "flags": ["-f" + probe],
        "default": 8,
        "with_flags": size if changed else 8,
        "changed": changed,
    }


def _receipt(changed: dict[str, bool]) -> dict:
    return {
        "toolchains": {_KEY: _BANNER},
        "observations": [{"toolchain": _KEY, **_obs(p, c)} for p, c in changed.items()],
    }


_ALL = {p.id: True for p in knowledge_witness.PROBES}


@pytest.fixture
def fake_compiler(monkeypatch):
    outcomes = {p: _obs(p, c) for p, c in _ALL.items()}
    banner = {"value": _BANNER}
    monkeypatch.setattr(
        knowledge_witness, "toolchain_key", lambda c: (_KEY, banner["value"])
    )
    monkeypatch.setattr(
        knowledge_witness,
        "observe",
        lambda c, probe: dict(outcomes[probe.id]),
    )
    return outcomes, banner


def test_a_reproducing_compiler_has_no_problems(fake_compiler):
    assert knowledge_reproduce.verify(_KEY, _receipt(_ALL), _LOCK) == []


@pytest.mark.parametrize("probe", sorted(_ALL))
def test_any_flipped_probe_is_reported(fake_compiler, probe):
    outcomes, _ = fake_compiler
    outcomes[probe] = _obs(probe, False)
    (problem,) = knowledge_reproduce.verify(_KEY, _receipt(_ALL), _LOCK)
    assert probe in problem and "changed" in problem


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("with_flags", 6),  # same verdict, different measurement
        ("default", 4),
        ("flags", ["-fother"]),
        ("error", ["cc: error: unknown argument"]),  # rejected where it measured
        ("error", None),  # a field present as null is not an absent field
    ],
)
def test_any_differing_measurement_is_reported(fake_compiler, field, value):
    outcomes, _ = fake_compiler
    probe = sorted(outcomes)[0]
    outcomes[probe] = {**outcomes[probe], field: value}
    (problem,) = knowledge_reproduce.verify(_KEY, _receipt(_ALL), _LOCK)
    assert probe in problem and field in problem


def test_another_compiler_build_is_reported(fake_compiler):
    _, banner = fake_compiler
    banner["value"] = "gcc-12 (Ubuntu 12.5.0) 12.5.0"
    (problem,) = knowledge_reproduce.verify(_KEY, _receipt(_ALL), _LOCK)
    assert "12.5.0" in problem


def test_a_probe_the_receipt_never_ran_is_reported(fake_compiler):
    partial = dict(_ALL)
    missing = sorted(partial)[0]
    del partial[missing]
    (problem,) = knowledge_reproduce.verify(_KEY, _receipt(partial), _LOCK)
    assert missing in problem


@pytest.mark.parametrize(
    ("key", "lock", "receipt"),
    [
        ("gcc99", _LOCK, _receipt(_ALL)),  # not locked
        (_KEY, _LOCK, {"toolchains": {}, "observations": []}),  # not in receipt
    ],
)
def test_an_unknown_toolchain_is_reported(key, lock, receipt):
    assert knowledge_reproduce.verify(key, receipt, lock)


def test_an_uninstalled_compiler_is_reported(monkeypatch):
    monkeypatch.setattr(knowledge_witness, "toolchain_key", lambda c: None)
    (problem,) = knowledge_reproduce.verify(_KEY, _receipt(_ALL), _LOCK)
    assert "not installed" in problem


def test_main_exits_nonzero_on_a_problem(monkeypatch, capsys):
    monkeypatch.setattr(knowledge_reproduce, "verify", lambda *a: ["x: broken"])
    assert knowledge_reproduce.main(["verify", "gcc12"]) == 1
    monkeypatch.setattr(knowledge_reproduce, "verify", lambda *a: [])
    assert knowledge_reproduce.main(["verify", "gcc12"]) == 0
    assert knowledge_reproduce.main(["matrix"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["include"]
