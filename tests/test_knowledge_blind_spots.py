# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""ADR-098 slice 3: blind spots, report-only.

Oracles: brute-force reachability over evidence atoms (a cause is observable
iff some declared configuration is a subset of what the run had), checked
against the pack rules directly; minimality of ``missing`` by trying every
smaller addition; and the public ``compare`` + ``to_json``/``to_markdown``
path for the invariant that knowledge never changes verdict or findings.
"""

from __future__ import annotations

import json
from itertools import chain, combinations

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.observability import EvidenceSource
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.knowledge import load_pack, parse_pack
from abicheck.model.knowledge.rules import rules_digest
from abicheck.policy.knowledge_blind_spots import (
    blind_spots,
    knowledge_section,
    run_evidence,
    run_platforms,
)
from abicheck.report.diff_report import to_json
from abicheck.report.dispatch_markdown import to_markdown
from abicheck.schemas import load_compare_report_schema
from tests.schema_validation import validate_instance

ATOMS = list(EvidenceSource)


def _subsets(items):
    return chain.from_iterable(combinations(items, n) for n in range(len(items) + 1))


ALL_EVIDENCE = [frozenset(s) for s in _subsets(ATOMS)]


@pytest.mark.parametrize(
    "evidence", ALL_EVIDENCE, ids=lambda e: "".join(sorted(e)) or "none"
)
def test_blind_exactly_when_no_configuration_fits(evidence):
    """Every atom subset x every committed two-sided rule."""
    pack = load_pack()
    blind = {s["rule"]: s for s in blind_spots(pack, evidence, frozenset())}
    for rule in pack.rules:
        if rule.trigger_form == "surface":
            continue  # hazard-lint only; pinned by its own test below
        observable = False
        for cfg in rule.observable_at:  # oracle: atom-by-atom membership
            if all(atom in evidence for atom in cfg):
                observable = True
        if rule.trigger_form == "finding_signature":
            # A cause whose findings the run still observes only loses its
            # attribution: no blind spot. Oracle: the catalog's alternatives.
            observable = observable or all(
                any(
                    all(atom in evidence for atom in alt)
                    for o in REGISTRY.get(ChangeKind[k]).observable_at
                    for alt in o.alternatives
                )
                for k in rule.predicts
            )
        assert (rule.id not in blind) is observable, (rule.id, sorted(evidence))
        if rule.id in blind:
            missing = frozenset(EvidenceSource(a) for a in blind[rule.id]["missing"])
            # adding `missing` makes the cause observable ...
            assert blind_spots(pack, evidence | missing, frozenset()) == [
                s
                for s in blind_spots(pack, evidence | missing, frozenset())
                if s["rule"] != rule.id
            ]
            # ... and no strictly smaller addition does (a cause rule can
            # also leave the list once its findings become observable)
            if rule.trigger_form == "finding_signature":
                continue
            for smaller in _subsets(sorted(missing)):
                if len(smaller) < len(missing):
                    still = {
                        s["rule"]
                        for s in blind_spots(pack, evidence | set(smaller), frozenset())
                    }
                    assert rule.id in still


@pytest.mark.parametrize(
    ("tiers", "layers", "expected"),
    [
        (["elf"], [], {"B"}),
        (["pe", "dwarf_advanced"], [], {"B", "D"}),
        (["macho", "header"], [], {"B", "H"}),
        (["header"], [], {"H"}),
        (["elf"], [{"layer": "L3_build", "status": "present"}], {"B", "BD"}),
        (["elf"], [{"layer": "L4_source_abi", "status": "partial"}], {"B", "S"}),
        (["elf"], [{"layer": "L5_source_graph", "status": "present"}], {"B", "G"}),
        (["elf"], [{"layer": "L3_build", "status": "not_collected"}], {"B"}),
        (["elf", "unknown_tier"], [{"layer": "L9", "status": "present"}], {"B"}),
    ],
)
def test_run_evidence_maps_tiers_and_collected_layers(tiers, layers, expected):
    assert {a.value for a in run_evidence(tiers, layers)} == expected


def _two_sided(pack):
    return [r for r in pack.rules if r.trigger_form != "surface"]


def test_platform_condition_filters_rules():
    pack = load_pack()
    elf_only = {
        r.id for r in _two_sided(pack) if r.conditions.get("platform") == ("elf",)
    }
    assert elf_only, "the committed pack has an ELF-only rule"
    on_pe = {s["rule"] for s in blind_spots(pack, frozenset(), run_platforms(["pe"]))}
    on_elf = {s["rule"] for s in blind_spots(pack, frozenset(), run_platforms(["elf"]))}
    assert not (elf_only & on_pe)
    assert elf_only <= on_elf
    # header-only run: platform unknown, nothing filtered
    unknown = {s["rule"] for s in blind_spots(pack, frozenset(), run_platforms([]))}
    assert unknown == {r.id for r in _two_sided(pack)}


def test_arch_condition_is_stated_not_guessed():
    pack = load_pack()
    spots = {s["rule"]: s for s in blind_spots(pack, frozenset(), frozenset())}
    for rule in _two_sided(pack):
        if arch := rule.conditions.get("arch"):
            assert spots[rule.id]["arch"] == list(arch)
        else:
            assert "arch" not in spots[rule.id]


def test_section_absent_when_nothing_is_blind():
    pack = load_pack()
    full = ["elf", "dwarf", "header"]
    layers = [{"layer": "L3_build", "status": "present"}]
    assert knowledge_section(pack, full, layers) is None
    empty = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest([]), "rules": []}
    )
    assert knowledge_section(empty, ["elf"], []) is None


def _snap(ver: str, funcs: list[Function]) -> AbiSnapshot:
    s = AbiSnapshot(library="libfoo.so", version=ver, elf=ElfMetadata())
    s.declarations.functions = funcs
    return s


def _fn(name: str) -> Function:
    return Function(
        name=name,
        mangled=f"_Z{len(name)}{name}v",
        return_type="int",
        visibility=Visibility.PUBLIC,
    )


@pytest.mark.parametrize(
    ("old_funcs", "new_funcs"),
    [
        (["a", "b"], ["a"]),  # breaking
        (["a"], ["a", "b"]),  # compatible addition
        (["a"], ["a"]),  # no change
    ],
)
def test_knowledge_never_changes_findings_or_verdict(old_funcs, new_funcs, monkeypatch):
    """Public path: the report with an empty pack and with the real pack differ
    only by the ``knowledge`` key (and its Markdown section)."""
    result = compare(
        _snap("1", [_fn(n) for n in old_funcs]), _snap("2", [_fn(n) for n in new_funcs])
    )
    with_pack = json.loads(to_json(result))
    md_with = to_markdown(result)
    for spot in with_pack["knowledge"]["blind_spots"]:
        assert f"`{spot['rule']}`" in md_with
    assert "(x86_64 only)" in md_with
    validate_instance(with_pack, load_compare_report_schema())
    assert with_pack["knowledge"]["blind_spots"], "binary-only run has blind spots"

    empty = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest([]), "rules": []}
    )
    import abicheck.report.policy_facts as pf

    monkeypatch.setattr(pf, "load_pack", lambda: empty)
    without = json.loads(to_json(result))
    assert "knowledge" not in without
    with_pack.pop("knowledge")
    assert with_pack == without
    md = to_markdown(result)
    assert "## Blind spots" not in md


@pytest.mark.parametrize(
    "data", [None, [], {"blind_spots": []}, {"blind_spots": ["x"]}]
)
def test_markdown_section_is_omitted_without_blind_spots(data):
    from abicheck.report.knowledge_markdown import render_knowledge_section

    assert render_knowledge_section(data) == []


def test_markdown_row_names_missing_evidence_in_words():
    from abicheck.report.knowledge_markdown import render_knowledge_section

    lines = render_knowledge_section(
        {"blind_spots": [{"rule": "r", "predicts": ["K"], "missing": ["BD", "D"]}]}
    )
    assert lines[-2] == "| `r` | `K` | build data + debug info |"


@pytest.mark.parametrize(
    ("tiers", "layers"),
    [
        (["header"], []),
        ([], []),
        (["header", "dwarf"], [{"layer": "L3_build", "status": "present"}]),
    ],
)
def test_no_binary_means_no_section(tiers, layers):
    """An API-level comparison (no binary either side) is out of scope, not blind."""
    assert knowledge_section(load_pack(), tiers, layers) is None


def test_api_level_compare_has_no_knowledge_key():
    a = AbiSnapshot(library="libfoo.so", version="1")
    a.declarations.functions = [_fn("a"), _fn("b")]
    b = AbiSnapshot(library="libfoo.so", version="2")
    b.declarations.functions = [_fn("a")]
    report = json.loads(to_json(compare(a, b)))
    assert "knowledge" not in report
    assert report["verdict"] == "BREAKING"


def test_surface_rules_never_appear_as_blind_spots():
    surface = {r.id for r in load_pack().rules if r.trigger_form == "surface"}
    assert surface, "the pack carries hazard-lint rules"
    spots = blind_spots(load_pack(), frozenset(), frozenset())
    assert not surface & {s["rule"] for s in spots}
