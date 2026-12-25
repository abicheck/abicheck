# SPDX-License-Identifier: Apache-2.0
"""The Linux checklist gates each diagnostic, its subject and a negative control."""

from __future__ import annotations

import platform
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.model import l2_checklist as model
from abiforge.model.config import Config, Toolchain, default_config
from abiforge.model.finding import Finding
from abiforge.model.l2_checklist import Observation, assess
from abiforge.operators import matrix
from abiforge.run import l2_checklist as runner, l2_checklist_elf as elf

CLEAN = Observation("NO_CHANGE", ())
#: The three witnesses that break no client compiled against the old release.
MILDER = {
    "SYMBOL_VERSION_DEFINED_REMOVED": "COMPATIBLE_WITH_RISK",
    "HANDLE_TYPE_CHANGED": "API_BREAK",
    "OPAQUE_INVARIANT_BROKEN": "COMPATIBLE_WITH_RISK",
}
HOST = Toolchain("gcc", 14, "gcc", "g++")


def _profile(lang: str) -> Config:
    return replace(default_config(lang, HOST), platform=("linux", "elf"), stripped=True)


def test_fixed_denominator_and_registry_ground_truth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, cpp = _profile("c"), _profile("c++")
    model.check_inventory(c, cpp)
    assert len(model.targets()) == 100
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
        assert op.requires(cfg) is None, kind
        assert cfg.flags.opt == "O2"
        assert cfg.follow_deps == (kind == "IMPORTED_SYMBOL_UNPROVIDED")
        exp = op.expect(cfg)
        # A singleton is required. A member of a wider choice is insufficient.
        assert kind in exp.expected or frozenset({kind}) in exp.any_of, kind
    monkeypatch.delitem(model.REGISTRY, "TYPE_FIELD_OFFSET_CHANGED")
    with pytest.raises(ValueError, match="missing.*TYPE_FIELD_OFFSET_CHANGED"):
        model.check_inventory(c, cpp)


def _witness(kind: str, backend: str) -> tuple[Finding, ...]:
    # Fixed detector payloads, in bits for layout and bytes for the vtable.
    def breaking(
        name: str,
        symbol: str,
        old: str | None,
        new: str | None,
        member: str | None = None,
    ) -> Finding:
        return Finding(
            name,
            symbol,
            impact="BREAKING",
            field_name=member,
            old_value=old,
            new_value=new,
        )

    wide = "long long int" if backend == "castxml" else "long long"
    return {
        "STRUCT_SIZE_CHANGED": (breaking("TYPE_SIZE_CHANGED", "point", "64", "128"),),
        "STRUCT_ALIGNMENT_CHANGED": (
            breaking("TYPE_ALIGNMENT_CHANGED", "point", "32", "64"),
        ),
        "STRUCT_FIELD_OFFSET_CHANGED": (
            breaking("TYPE_FIELD_OFFSET_CHANGED", "point", "32", "64", "y"),
        ),
        "STRUCT_FIELD_REMOVED": (
            breaking("TYPE_FIELD_REMOVED", "rec", None, None, "tag"),
        ),
        "STRUCT_FIELD_TYPE_CHANGED": (
            breaking("TYPE_FIELD_TYPE_CHANGED", "point", "int", wide, "x"),
        ),
        "VIRTUAL_METHOD_ADDED": (
            breaking(
                "TYPE_VTABLE_CHANGED",
                "Widget",
                "_ZN6Widget4readEv",
                "_ZN6Widget4moreEv, _ZN6Widget4readEv",
            ),
            breaking("VTABLE_SLOT_COUNT_CHANGED", "_ZTV6Widget", "24", "32"),
            Finding("FUNC_ADDED", "_ZN6Widget4moreEv"),
        ),
        "FUNC_LIKELY_RENAMED": (
            breaking("FUNC_LIKELY_RENAMED", "r_run", "r_run", "mylib_r_run"),
            Finding("FUNC_REMOVED", "r_run"),
            Finding("FUNC_ADDED", "mylib_r_run"),
        ),
    }.get(kind, (Finding(kind, model.targets()[kind].symbol),))


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("kind", sorted(model.targets()))
def test_every_witness_needs_the_right_finding_and_control(
    kind: str, backend: str
) -> None:
    alternate = model.alternatives(backend).get(kind)
    verdict = MILDER.get(kind, "BREAKING")
    found = Observation(verdict, _witness(kind, backend))
    first, *rest = found.findings
    status, reason = assess(kind, backend, found, CLEAN)
    if alternate:
        assert status == "alternative" and reason
        assert assess(kind, backend, replace(found, findings=()), CLEAN)[0] == "failed"
    elif kind == "IMPORTED_SYMBOL_UNPROVIDED":
        assert status == "dependency-closure" and reason
    else:
        assert status == "matched", reason
    for wrong in (
        replace(found, findings=(replace(first, symbol="other"), *rest)),
        replace(found, findings=(replace(first, kind="OTHER"), *rest)),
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
    removed = Observation("BREAKING", (Finding("FUNC_REMOVED", subject),))
    assert assess("FUNC_DELETED", backend, removed, CLEAN)[0] == "failed"


def test_unrelated_break_on_control_is_not_a_pass() -> None:
    positive = Observation("BREAKING", (Finding("FUNC_REMOVED", "get_count"),))
    unrelated = Observation("COMPATIBLE", (Finding("TYPE_SIZE_CHANGED", "Row"),))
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
    assert report["counts"] == {"failed": 100}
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


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("kind", [*model.alternatives("clang"), "FUNC_LIKELY_RENAMED"])
def test_wrong_payload_cannot_borrow_another_break(kind: str, backend: str) -> None:
    facts = _witness(kind, backend)
    first, *rest = facts
    unrelated = Finding("FUNC_REMOVED", "other", impact="BREAKING")
    for incorrect in (
        (first, *facts),
        (replace(first, field_name="wrong"), *rest),
        (replace(first, old_value="wrong"), *rest),
        (replace(first, new_value="wrong"), *rest),
        (replace(first, impact="COMPATIBLE"), *rest),
        *(facts[:i] + facts[i + 1 :] for i in range(len(facts))),
    ):
        positive = Observation("BREAKING", (*incorrect, unrelated))
        assert assess(kind, backend, positive, CLEAN)[0] == "failed"
    if kind in model.alternatives(backend):
        duplicate = Finding(kind, first.symbol)
        assert (
            assess(kind, backend, Observation("BREAKING", (*facts, duplicate)), CLEAN)[
                0
            ]
            == "failed"
        )


def test_report_preserves_each_field_with_its_units_and_impact() -> None:
    facts = _witness("STRUCT_FIELD_OFFSET_CHANGED", "clang")
    report = runner._record(Observation("BREAKING", facts * 2))
    assert len(report["details"]) == 2
    row = report["details"][0]
    assert (row["field_name"], row["old_value"], row["new_value"], row["impact"]) == (
        "y",
        "32",
        "64",
        "BREAKING",
    )


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 ELF",
)
def test_provider_loss_requires_a_complete_closure(tmp_path: Path) -> None:
    from abiforge.model.seeds import ELF_SEED
    from abiforge.operators.dependencies import DEPENDENCY_OPERATORS
    from abiforge.run import l2_checklist_deps

    op = next(o for o in DEPENDENCY_OPERATORS if o.name == "import_left_unprovided")
    cfg = runner._config("c", "castxml", op.name)
    report = l2_checklist_deps.replay(tmp_path, op, ELF_SEED, cfg)
    rows = report["installations"]
    assert rows["old"]["client_exit"] == rows["control"]["client_exit"] == 0
    assert rows["control"]["B+H+deps"]["verdict"] == "NO_CHANGE"
    assert rows["lost_export"]["client_exit"] != 0
    assert rows["lost_export"]["B+H"]["claims"] == []
    assert rows["lost_export"]["B+H+deps"]["claims"] == [
        ("IMPORTED_SYMBOL_UNPROVIDED", "kdep_missing")
    ]
    assert rows["unavailable"]["B+H+deps"]["claims"] == [
        ("RUNTIME_NEEDED_UNRESOLVED", "libabiforge-kdep.so")
    ]
