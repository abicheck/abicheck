# SPDX-License-Identifier: Apache-2.0
"""The Linux checklist gates each diagnostic, its subject and a negative control."""

from __future__ import annotations

import platform
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.model import l2_checklist as model
from abiforge.model.config import Config, Toolchain, default_config
from abiforge.model.l2_checklist import Observation, assess
from abiforge.operators import matrix
from abiforge.run import l2_checklist as runner, l2_checklist_elf as elf

CLEAN = Observation("NO_CHANGE", frozenset())
HOST = Toolchain("gcc", 14, "gcc", "g++")


def _profile(lang: str) -> Config:
    return replace(default_config(lang, HOST), platform=("linux", "elf"), stripped=True)


def test_fixed_denominator_and_registry_ground_truth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, cpp = _profile("c"), _profile("c++")
    model.check_inventory(c, cpp)
    assert len(model.targets()) == 99
    assert not model.REGISTRY.keys() & model.NATIVE.keys()
    assert {
        t.edit for t in model.targets().values() if t.seed == "elf"
    } == elf._EXPECTED.keys()
    ops = {(s.name, op.name): (op, s) for op, s in matrix()}
    monkeypatch.setattr(runner, "label_toolchain", lambda cc: replace(HOST, family=cc))
    for kind, t in model.REGISTRY.items():
        op, seed = ops[t.seed, t.edit]
        cfg = replace(
            runner._config(seed.lang, "clang", op.name), platform=("linux", "elf")
        )
        assert cfg.evidence_set.atoms == {"B", "H"}
        assert cfg.flags.opt == "O2"
        assert cfg.follow_deps == (kind == "IMPORTED_SYMBOL_UNPROVIDED")
        exp = op.expect(cfg)
        # A singleton is required. A member of a wider choice is insufficient.
        assert kind in exp.expected or frozenset({kind}) in exp.any_of, kind
    monkeypatch.delitem(model.REGISTRY, "TYPE_FIELD_OFFSET_CHANGED")
    with pytest.raises(ValueError, match="missing.*TYPE_FIELD_OFFSET_CHANGED"):
        model.check_inventory(c, cpp)


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("kind", sorted(model.targets()))
def test_every_witness_needs_the_right_finding_and_control(
    kind: str, backend: str
) -> None:
    target = model.targets()[kind]
    alternate = model.alternatives(backend).get(kind)
    expected = alternate.kind if alternate else kind
    verdict = (
        "COMPATIBLE_WITH_RISK"
        if kind == "SYMBOL_VERSION_DEFINED_REMOVED"
        else "BREAKING"
    )
    found = Observation(verdict, frozenset({(expected, target.symbol)}))
    status, reason = assess(kind, backend, found, CLEAN)
    if alternate:
        assert status == "alternative" and reason
        assert (
            assess(kind, backend, replace(found, findings=frozenset()), CLEAN)[0]
            == "failed"
        )
    elif kind == "IMPORTED_SYMBOL_UNPROVIDED":
        assert status == "dependency-closure" and reason
    else:
        assert status == "matched", reason
    for wrong in (
        replace(found, findings=frozenset({(expected, "other")})),
        replace(found, findings=frozenset({("OTHER", target.symbol)})),
        replace(found, verdict="NO_CHANGE"),
    ):
        assert assess(kind, backend, wrong, CLEAN)[0] == "failed"
    for noisy in (
        found,
        replace(found, verdict="COMPATIBLE"),
        replace(CLEAN, verdict="API_BREAK"),
    ):
        assert assess(kind, backend, found, noisy)[0] == "failed"


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_missing_export_cannot_replace_deletion_evidence(backend: str) -> None:
    subject = model.targets()["FUNC_DELETED"].symbol
    removed = Observation("BREAKING", frozenset({("FUNC_REMOVED", subject)}))
    assert assess("FUNC_DELETED", backend, removed, CLEAN)[0] == "failed"


def test_unrelated_break_on_control_is_not_a_pass() -> None:
    positive = Observation("BREAKING", frozenset({("FUNC_REMOVED", "get_count")}))
    unrelated = Observation("COMPATIBLE", frozenset({("TYPE_SIZE_CHANGED", "Row")}))
    assert assess("FUNC_REMOVED", "clang", positive, unrelated)[0] == "failed"


def test_no_silent_omission_or_substitution() -> None:
    rows = {k: {"status": "matched"} for k in model.targets()}
    rows["UNKNOWN"] = rows.pop("FUNC_DELETED")
    with pytest.raises(ValueError, match="FUNC_DELETED.*UNKNOWN"):
        runner._progress(rows)


def test_failed_build_retains_each_affected_obligation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(runner, "_config", lambda lang, backend: _profile(lang))

    def unavailable(*args: object) -> None:
        raise RuntimeError("toolchain unavailable")

    monkeypatch.setattr(runner, "_registry_pair", unavailable)
    monkeypatch.setattr(elf, "replay", unavailable)
    report = runner.audit(tmp_path, "castxml")
    assert report["counts"] == {"failed": 99}
    assert report["diagnostics"]["VAR_REMOVED_ELF_ONLY"]["case"] == "elf/unlisted"
    assert report["diagnostics"]["FUNC_REMOVED_ELF_ONLY"]["case"] == "elf/unlisted"
    assert all(
        "toolchain unavailable" in row["error"]
        for row in report["experiments"].values()
    )


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 ELF",
)
def test_real_alias_change_and_private_control(tmp_path: Path) -> None:
    change, control, facts = elf.replay(tmp_path, "alias", "castxml")
    assert facts == {"old": "base", "new": "other", "control": "base"}
    assert assess(
        "EXPORTED_OBJECT_ALIAS_CHANGED",
        "castxml",
        runner._observe(change),
        runner._observe(control),
    ) == ("matched", "")
