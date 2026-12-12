# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""ADR-098 slice 4: predictions from recorded build-flag changes, report-only.

Oracles: the real build-data adapter (``derive_build_options``) for the
option keys a rule listens to; an atom-by-atom observability check over all
64 evidence configurations for the outcome; and the public ``compare`` CLI on
stored snapshots carrying build data, for the trigger, every outcome and the
invariant that predictions never change findings, verdict or exit code.
"""

from __future__ import annotations

import json
from itertools import chain, combinations
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.buildsource.adapters.adapter_shared import derive_build_options
from abicheck.buildsource.build_evidence import (
    BuildEvidence,
    BuildOption,
    CompileUnit,
)
from abicheck.buildsource.model import (
    BuildSourceManifest,
    CoverageStatus,
    LayerCoverage,
)
from abicheck.buildsource.pack import BuildSourcePack
from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, RecordType, TypeField
from abicheck.model.build_mode_facts import (
    BuildMode,
    BuildModeProvenance,
    CompilerFamily,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.observability import EvidenceSource
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.knowledge import load_pack, parse_pack
from abicheck.model.knowledge.rules import rules_digest
from abicheck.policy.knowledge_predictions import (
    observed_kinds,
    predictions,
    producer_changes,
)
from abicheck.report.knowledge_markdown import render_knowledge_section
from abicheck.schemas import load_compare_report_schema
from abicheck.serialization import save_snapshot
from tests.schema_validation import validate_instance

_FLAG_RULES = [r for r in load_pack().rules if r.trigger_form == "flag_delta"]
_ALL_ATOMS = list(EvidenceSource)


def _subsets(items):
    return chain.from_iterable(combinations(items, n) for n in range(len(items) + 1))


@pytest.mark.parametrize("rule", _FLAG_RULES, ids=lambda r: r.id)
def test_build_option_keys_match_the_real_adapter(rule):
    """Every spelling of the flag lands on a listed key, and every listed key
    comes from some spelling, as the build-data adapter itself records it."""
    derived = {
        opt.key
        for spelling in rule.trigger["spellings"]
        for opt in derive_build_options(
            [CompileUnit(id="cu://a", language="CXX", abi_relevant_flags=[spelling])]
        )
    }
    assert derived == set(rule.trigger["build_options"])


def _option_change(key: str, old: str | None = None, new: str | None = "1") -> Change:
    return Change(
        kind=ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED,
        symbol=f"build-option:{key}",
        description="",
        old_value=old,
        new_value=new,
    )


def _kind_change(kind: str) -> Change:
    return Change(kind=ChangeKind[kind], symbol="S", description="")


@pytest.mark.parametrize("rule", _FLAG_RULES, ids=lambda r: r.id)
def test_outcomes_over_every_evidence_configuration(rule):
    key = rule.trigger["build_options"][0]
    for atoms in _subsets(_ALL_ATOMS):
        evidence = frozenset(atoms)
        observable = any(
            all(atom in evidence for atom in cfg) for cfg in rule.observable_at
        )
        for seen in _subsets(rule.predicts):
            recorded = [_option_change(key)] + [_kind_change(k) for k in seen]
            (entry,) = [
                e
                for e in predictions(load_pack(), recorded, evidence, frozenset())
                if e["rule"] == rule.id
            ]
            for item in entry["predicted"]:
                if not observable:
                    expected = "unobservable_here"
                elif item["kind"] in seen:
                    expected = "confirmed"
                else:
                    expected = "not_observed"
                assert item["outcome"] == expected, (rule.id, atoms, seen, item)
                if expected == "unobservable_here":
                    fills = [
                        cfg
                        for cfg in rule.observable_at
                        if cfg
                        <= evidence | {EvidenceSource(a) for a in item["missing"]}
                    ]
                    assert fills, "missing must complete some configuration"
                else:
                    assert "missing" not in item


def test_only_a_recorded_change_to_the_rules_option_triggers():
    pack = load_pack()
    everything = frozenset(_ALL_ATOMS)
    assert predictions(pack, [], everything, frozenset()) == []
    unrelated = [_option_change("lto"), _kind_change("TYPE_SIZE_CHANGED")]
    assert predictions(pack, unrelated, everything, frozenset()) == []
    (entry,) = predictions(
        pack, [_option_change("enum_size", "int", "short")], everything, frozenset()
    )
    assert entry["rule"] == "layout.fshort-enums.enum-width"
    assert entry["build_changes"] == [
        {"option": "enum_size", "old": "int", "new": "short"}
    ]


def test_platform_condition_filters_and_arch_is_stated():
    raw = {
        "id": "x.only-pe",
        "trigger": {"flag_delta": {"flag": "-fx", "build_options": ["fx"]}},
        "conditions": {"platform": ["pe"], "arch": ["x86_64"]},
        "predicts": ["TYPE_SIZE_CHANGED"],
        "observable_at": ["{B,D}"],
        "oracle": {
            "consumer_outcome": "runtime_divergence",
            "witnesses": [{"receipt": "r", "family": "gcc", "version": "13"}],
        },
    }
    pack = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest([raw]), "rules": [raw]}
    )
    recorded = [_option_change("fx")]
    evidence = frozenset(_ALL_ATOMS)
    assert predictions(pack, recorded, evidence, frozenset({"elf"})) == []
    (entry,) = predictions(pack, recorded, evidence, frozenset({"pe"}))
    assert entry["arch"] == ["x86_64"]


# -- public path: stored snapshots with build data through `compare` ---------


def _snap(version: str, packing: str | None, size_bits: int) -> AbiSnapshot:
    options = (
        []
        if packing is None
        else [BuildOption(key="struct_packing", value=packing, abi_relevant=True)]
    )
    pack = BuildSourcePack(
        root="",
        build_evidence=BuildEvidence(build_options=options),
        manifest=BuildSourceManifest(
            coverage=[LayerCoverage(layer="L3_build", status=CoverageStatus.PRESENT)]
        ),
    )
    second = 32 if size_bits == 64 else 8
    record = RecordType(
        name="S",
        kind="struct",
        size_bits=size_bits,
        fields=[
            TypeField(name="c", type="char", offset_bits=0),
            TypeField(name="i", type="int", offset_bits=second),
        ],
    )
    return AbiSnapshot(
        library="libfoo.so",
        version=version,
        functions=[Function(name="f", mangled="f", return_type="void")],
        types=[record],
        elf=ElfMetadata(),
        from_headers=True,
        build_source=pack,
    )


def _compare(tmp_path: Path, old: AbiSnapshot, new: AbiSnapshot):
    save_snapshot(old, tmp_path / "old.json")
    save_snapshot(new, tmp_path / "new.json")
    out, md = tmp_path / "r.json", tmp_path / "r.md"
    res = CliRunner().invoke(
        main,
        [
            "compare",
            str(tmp_path / "old.json"),
            str(tmp_path / "new.json"),
            "-o",
            f"json={out}",
            "-o",
            f"markdown={md}",
        ],
    )
    return res, json.loads(out.read_text(encoding="utf-8")), md.read_text("utf-8")


def _fpack(report: dict) -> dict:
    (entry,) = [
        p
        for p in report["knowledge"]["predictions"]
        if p["rule"] == "layout.fpack-struct.record-size"
    ]
    return entry


@pytest.mark.parametrize(
    ("new_size", "outcome", "row"),
    [
        (40, "confirmed", "observed"),
        (64, "not_observed", "not observed: no affected type surfaced"),
    ],
)
def test_compare_reports_the_prediction_for_a_recorded_flag_change(
    tmp_path, new_size, outcome, row
):
    res, report, md = _compare(
        tmp_path, _snap("1", None, 64), _snap("2", "1", new_size)
    )
    assert res.exit_code in (0, 1, 2, 4), res.output
    validate_instance(report, load_compare_report_schema())
    entry = _fpack(report)
    assert entry["build_changes"] == [
        {"option": "struct_packing", "old": "natural", "new": "1"}
    ]
    assert entry["predicted"] == [{"kind": "TYPE_SIZE_CHANGED", "outcome": outcome}]
    # Neither side recorded its compiler (ADR-098 D8).
    assert entry["toolchain_scope"] == "unknown"
    assert (
        f"| `layout.fpack-struct.record-size` (build compiler not recorded) "
        f"| `struct_packing`: natural → 1 "
        f"| `TYPE_SIZE_CHANGED` | {row} |"
    ) in md


@pytest.mark.parametrize(
    ("family", "version", "scope", "label"),
    [
        (CompilerFamily.GCC, "13.3.0", "witnessed", ""),
        (CompilerFamily.CLANG, "18.1.3", "witnessed", ""),
        (
            CompilerFamily.GCC,
            "9.4.0",
            "extrapolated",
            " (compiler version not witnessed)",
        ),
        (CompilerFamily.CLANG, None, "unknown", " (build compiler not recorded)"),
        (CompilerFamily.MSVC, "19.38", None, None),
    ],
)
def test_compare_scopes_the_prediction_by_the_new_sides_compiler(
    tmp_path, family, version, scope, label
):
    """The NEW side's recorded compiler decides D8 scope on the CLI path; an
    old side built by a different compiler does not."""
    old, new = _snap("1", None, 64), _snap("2", "1", 40)
    old.build_mode = BuildMode(
        compiler_family=CompilerFamily.MSVC,
        provenance=BuildModeProvenance(compiler_version="19.38"),
    )
    new.build_mode = BuildMode(
        compiler_family=family,
        provenance=BuildModeProvenance(compiler_version=version),
    )
    _, report, md = _compare(tmp_path, old, new)
    rules = {p["rule"]: p for p in report["knowledge"]["predictions"]}
    if scope is None:  # a family the rule does not declare: no prediction
        assert "layout.fpack-struct.record-size" not in rules
        return
    validate_instance(report, load_compare_report_schema())
    assert rules["layout.fpack-struct.record-size"]["toolchain_scope"] == scope
    assert f"| `layout.fpack-struct.record-size`{label} |" in md


def test_compare_without_headers_says_the_prediction_cannot_be_observed(tmp_path):
    old, new = _snap("1", None, 64), _snap("2", "1", 40)
    old.from_headers = new.from_headers = False
    _, report, md = _compare(tmp_path, old, new)
    assert report["knowledge"]["evidence"] == ["B", "BD"]
    assert _fpack(report)["predicted"] == [
        {"kind": "TYPE_SIZE_CHANGED", "outcome": "unobservable_here", "missing": ["H"]}
    ]
    assert "cannot be observed here: add public headers" in md


def test_no_flag_change_means_no_prediction(tmp_path):
    _, report, md = _compare(tmp_path, _snap("1", "1", 40), _snap("2", "1", 40))
    assert report["knowledge"]["predictions"] == []
    assert "## Predictions vs observations" not in md


def test_predictions_never_change_findings_verdict_or_exit(tmp_path, monkeypatch):
    old, new = _snap("1", None, 64), _snap("2", "1", 40)
    res_with, with_pack, _ = _compare(tmp_path, old, new)
    assert _fpack(with_pack)["predicted"][0]["outcome"] == "confirmed"
    empty = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest([]), "rules": []}
    )
    import abicheck.report.policy_facts as pf

    monkeypatch.setattr(pf, "load_pack", lambda: empty)
    res_without, without, md = _compare(tmp_path, old, new)
    assert "knowledge" not in without
    assert res_with.exit_code == res_without.exit_code
    with_pack.pop("knowledge")
    for doc in (with_pack, without):  # wall-clock timing differs per run
        doc["evidence_metrics"].pop("extractor.duration_seconds")
    assert with_pack == without
    assert "## Predictions vs observations" not in md


def test_a_suppressed_flag_change_still_triggers_but_reconciled_kinds_do_not_confirm():
    from abicheck.checker_types import DiffResult
    from abicheck.report.policy_facts import knowledge_for

    result = DiffResult(old_version="1", new_version="2", library="l")
    result.evidence_tiers = ["elf", "header"]
    result.layer_coverage = [{"layer": "L3_build", "status": "present"}]
    result.suppressed_changes = [_option_change("struct_packing")]
    result.reconciled_changes = [_kind_change("TYPE_SIZE_CHANGED")]
    knowledge = knowledge_for(result)
    assert knowledge is not None
    (entry,) = knowledge["predictions"]
    assert entry["predicted"] == [
        {"kind": "TYPE_SIZE_CHANGED", "outcome": "not_observed"}
    ]


# -- Markdown -----------------------------------------------------------------


@pytest.mark.parametrize(
    "data", [None, {}, {"predictions": []}, {"predictions": ["x"]}]
)
def test_markdown_predictions_section_is_omitted_without_predictions(data):
    assert "## Predictions vs observations" not in render_knowledge_section(data)


def test_markdown_rows_spell_unset_values_and_arch():
    lines = render_knowledge_section(
        {
            "predictions": [
                {
                    "rule": "r",
                    "flag": "-mx",
                    "arch": ["x86_64"],
                    "build_changes": [{"option": "-mx", "old": None, "new": "-mx"}],
                    "predicted": [
                        {
                            "kind": "K",
                            "outcome": "unobservable_here",
                            "missing": ["BD", "D"],
                        }
                    ],
                }
            ],
            "blind_spots": [],
        }
    )
    assert lines[-2] == (
        "| `r` (x86_64 only) | `-mx`: not set → -mx | `K` "
        "| cannot be observed here: add build data + debug info |"
    )
    assert "## Blind spots" not in lines


@pytest.mark.parametrize(
    ("toolchain", "scope"),
    [
        (("gcc", (13, 3, 0)), "witnessed"),
        (("clang", (18, 1, 3)), "witnessed"),
        (("gcc", (15, 1, 0)), "extrapolated"),
        ((None, None), "unknown"),
        (("msvc", (19, 40)), None),  # the rule declares gcc and clang only
    ],
)
def test_prediction_carries_or_drops_by_compiler_scope(toolchain, scope):
    """ADR-098 D8: every entry states its scope against the witnessed span; a
    compiler the rule does not declare yields no entry at all."""
    got = predictions(
        load_pack(),
        [_option_change("enum_size", "int", "short")],
        frozenset(_ALL_ATOMS),
        frozenset(),
        toolchain,
    )
    assert [e["toolchain_scope"] for e in got] == ([scope] if scope else [])


def test_markdown_escapes_option_values_and_labels_scope():
    """A stored value holding a pipe or a newline stays inside its cell, and a
    non-witnessed scope is said next to the cause."""
    lines = render_knowledge_section(
        {
            "predictions": [
                {
                    "rule": "r",
                    "flag": "-D_X",
                    "toolchain_scope": "unknown",
                    "build_changes": [
                        {"option": "define:_X", "old": "1|2", "new": "a\nb"}
                    ],
                    "predicted": [{"kind": "K", "outcome": "confirmed"}],
                }
            ],
        }
    )
    row = lines[-2]
    assert row.startswith("| `r` (build compiler not recorded) | ")
    assert "1\\|2" in row and "a b" in row
    assert row.replace("\\|", "").count("|") == 5


# --- producer-string trigger and catalog relations --------------------------


def _drift(old: str | None, new: str | None, symbol: str = "<toolchain>") -> Change:
    return Change(
        kind=ChangeKind.TOOLCHAIN_FLAG_DRIFT,
        symbol=symbol,
        description="",
        old_value=old,
        new_value=new,
    )


def _producer_rows(change: Change, rule_id: str) -> list[dict]:
    (rule,) = [r for r in load_pack().rules if r.id == rule_id]
    return producer_changes(rule, {change.symbol: [change]})


@pytest.mark.parametrize(
    ("old", "new", "rows"),
    [
        (None, "-fpack-struct", [(None, "-fpack-struct")]),
        (None, "-fpack-struct=1", [(None, "-fpack-struct=1")]),
        (
            "-fpack-struct=1",
            "-fpack-struct=2",
            [("-fpack-struct=1", "-fpack-struct=2")],
        ),
        ("-fpack-struct=1,-m64", None, [("-fpack-struct=1", None)]),
        ("-m64", "-fno-common,-m64", []),  # an unrelated flag changed
        ("-fpack-struct=1", "-fpack-struct=1,-m64", []),  # the rule's flag did not
        (None, "-fpack-structure", []),  # a prefix that is not the flag
    ],
)
def test_producer_flag_changes_are_matched_by_the_rules_spellings(old, new, rows):
    got = _producer_rows(_drift(old, new), "layout.fpack-struct.record-size")
    assert [(r["old"], r["new"]) for r in got] == rows
    assert all(r["option"] == "DW_AT_producer" for r in got)


@pytest.mark.parametrize(
    ("old", "new", "rows"),
    [
        # Labels as compare/toolchain_flags spells them for ``<char>``.
        (
            "signed (default for x64)",
            "unsigned (-funsigned-char)",
            [(None, "-funsigned-char")],
        ),
        (
            "unsigned (-funsigned-char)",
            "signed (-fsigned-char)",
            [("-funsigned-char", "-fsigned-char")],
        ),
        # Only the DWARF encodings differ: no flag spelled on either side.
        ("signed (DWARF char encoding)", "unsigned (DWARF char encoding)", []),
    ],
)
def test_a_char_signedness_finding_is_a_producer_change(old, new, rows):
    got = _producer_rows(
        _drift(old, new, symbol="<char>"), "abi.funsigned-char.char-sign"
    )
    assert [(r["old"], r["new"]) for r in got] == rows


def test_a_drift_on_another_symbol_is_not_a_producer_change():
    assert (
        _producer_rows(
            _drift(None, "-fpack-struct", symbol="build-option:x"),
            "layout.fpack-struct.record-size",
        )
        == []
    )


@pytest.mark.parametrize(
    ("recorded", "establishes"),
    [
        (ChangeKind.TYPE_SIZE_CHANGED, {"TYPE_SIZE_CHANGED"}),
        (ChangeKind.STRUCT_SIZE_CHANGED, {"STRUCT_SIZE_CHANGED", "TYPE_SIZE_CHANGED"}),
        (
            ChangeKind.STRUCT_FIELD_OFFSET_CHANGED,
            {"STRUCT_FIELD_OFFSET_CHANGED", "TYPE_FIELD_OFFSET_CHANGED"},
        ),
    ],
)
def test_a_recorded_kind_establishes_the_kinds_its_relations_name(
    recorded, establishes
):
    """Oracle: the catalog's own relation targets, read independently."""
    from abicheck.model.change_catalog.assembled import REGISTRY

    targets = {ChangeKind(t).name for t in REGISTRY.get(recorded).relations.targets()}
    got = observed_kinds([Change(kind=recorded, symbol="S", description="")])
    assert got == establishes == {recorded.name, *targets}
