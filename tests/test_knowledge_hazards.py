# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""ADR-098 slice 5: single-version hazard lint under ``compare --no-baseline``.

Oracles: the raw witness receipt (read directly, not through the exporter)
for which libstdc++ templates the container predicate may name; independent
sibling spellings, positive and negative, for each predicate; and the public
``compare --no-baseline`` CLI for the findings, their marking and the exit
code, plus a two-sided ``compare`` that must never emit them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from abicheck.model.build_mode_facts import (
    BuildMode,
    BuildModeProvenance,
    CompilerFamily,
)
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.fact import Fact
from abicheck.model.knowledge import load_pack
from abicheck.policy.knowledge_hazards import (
    LIBSTDCXX_DEBUG_TEMPLATES,
    SURFACE_PREDICATES,
    hazard_findings,
    libstdcxx_debug_container_in_layout,
    long_double_in_layout,
    wchar_in_layout,
)
from abicheck.schemas import load_audit_report_schema
from abicheck.serialization import save_snapshot
from abiforge.run.knowledge_witness import _UNSUPPORTED_OPTION_MARKERS
from tests.schema_validation import validate_instance

RECEIPT = (
    Path(__file__).resolve().parent.parent
    / "abiforge"
    / "receipts"
    / "knowledge"
    / "receipt.json"
)
_SURFACE_RULES = [r for r in load_pack().rules if r.trigger_form == "surface"]


@pytest.mark.parametrize(
    ("predicate", "spelling", "expected"),
    [
        (wchar_in_layout, "wchar_t", True),
        (wchar_in_layout, "const wchar_t", True),
        (wchar_in_layout, "wchar_t[8]", True),
        (wchar_in_layout, "wchar_t *", False),  # a pointer keeps its size
        (wchar_in_layout, "const wchar_t &", False),
        (wchar_in_layout, "char16_t", False),
        (wchar_in_layout, "WCHAR", False),  # a typedef is not seen: lower bound
        (long_double_in_layout, "long double", True),
        (long_double_in_layout, "double long", True),
        (long_double_in_layout, "volatile long double[2]", True),
        (long_double_in_layout, "double", False),
        (long_double_in_layout, "long", False),
        (long_double_in_layout, "long double *", False),
        (long_double_in_layout, "long double _Complex", True),
        (libstdcxx_debug_container_in_layout, "std::vector<int>", True),
        (
            libstdcxx_debug_container_in_layout,
            "std::vector<int, std::allocator<int> >",
            True,
        ),
        (libstdcxx_debug_container_in_layout, "std::__cxx11::list<int>", True),
        (libstdcxx_debug_container_in_layout, "std::map<std::string, int>", True),
        (libstdcxx_debug_container_in_layout, "std::__1::vector<int>", False),  # libc++
        (libstdcxx_debug_container_in_layout, "std::string", False),
        (libstdcxx_debug_container_in_layout, "std::array<int, 2>", False),
        (libstdcxx_debug_container_in_layout, "const std::vector<int>", True),
        (libstdcxx_debug_container_in_layout, "std::vector<int>[2]", True),
        (libstdcxx_debug_container_in_layout, "const std::map<int, int>[2][3]", True),
        (libstdcxx_debug_container_in_layout, "std::vector<int> const", True),
        (libstdcxx_debug_container_in_layout, "const std::vector<int> &", False),
        (libstdcxx_debug_container_in_layout, "std::vector<int> *[2]", False),
        (libstdcxx_debug_container_in_layout, "std::vector<int> *", False),
        (libstdcxx_debug_container_in_layout, "mylib::vector<int>", False),
        (libstdcxx_debug_container_in_layout, "std::vector<int>::iterator", False),
    ],
)
def test_predicates_on_sibling_spellings(predicate, spelling, expected):
    assert predicate(spelling) is expected


def test_container_set_is_exactly_what_the_receipt_witnessed():
    """A template is named iff ``-D_GLIBCXX_DEBUG`` changed its size on every
    toolchain the receipt ran; ``string`` and ``array`` were probed and did not."""
    observations = json.loads(RECEIPT.read_text(encoding="utf-8"))["observations"]
    by_template: dict[str, set[bool]] = {}
    for o in observations:
        if o["probe"] == "glibcxx-debug":
            by_template.setdefault("vector", set()).add(o["changed"])
        elif o["probe"].startswith("glibcxx-debug-"):
            name = o["probe"][len("glibcxx-debug-") :]
            by_template.setdefault(name, set()).add(o["changed"])
    changed = {name for name, seen in by_template.items() if seen == {True}}
    assert {"string", "array"} <= set(by_template) - changed
    assert changed == LIBSTDCXX_DEBUG_TEMPLATES


@pytest.mark.parametrize("rule", _SURFACE_RULES, ids=lambda r: r.id)
def test_every_surface_rule_names_known_predicates(rule):
    names = rule.conditions["surface_has"]
    assert names and set(names) <= set(SURFACE_PREDICATES)


def _record(name: str, *types: str) -> RecordType:
    return RecordType(
        name=name,
        kind="struct",
        size_bits=64 * len(types),
        fields=[
            TypeField(name=f"m{i}", type=t, offset_bits=64 * i)
            for i, t in enumerate(types)
        ],
    )


def _snap(
    *records: RecordType,
    machine: str = "EM_X86_64",
    private: tuple[RecordType, ...] = (),
    **kw,
) -> AbiSnapshot:
    """*records* are reached from a public function; *private* ones are not."""
    s = AbiSnapshot(
        library="libfoo.so",
        version="2",
        elf=ElfMetadata(machine=machine) if machine is not None else None,
        from_headers=True,
        **kw,
    )
    s.declarations.functions = [
        Function(
            name=f"use_{r.name}",
            mangled=f"use_{r.name}",
            return_type="void",
            params=[Param(name="p", type=f"{r.name} *")],
        )
        for r in records
    ] or [Function(name="f", mangled="f", return_type="void")]
    s.declarations.types = [*records, *private]
    return s


def _rules(changes) -> set[tuple[str, str]]:
    return {(c.symbol, c.new_value) for c in changes}


def test_one_finding_per_record_and_rule_marked_candidate_side():
    snap = _snap(
        _record("Opts", "wchar_t[8]", "long double", "std::vector<int>", "wchar_t"),
        _record("Safe", "wchar_t *", "std::string", "int"),
    )
    found = hazard_findings(load_pack(), snap)
    assert _rules(found) == {
        ("Opts", "hazard.wchar-in-layout.fshort-wchar"),
        ("Opts", "hazard.long-double-in-layout.mlong-double"),
        ("Opts", "hazard.libstdcxx-container-in-layout.glibcxx-debug"),
    }
    assert all(c.kind is ChangeKind.BUILD_CONFIG_LAYOUT_HAZARD for c in found)
    assert all(c.candidate_side_enrichment for c in found)
    (wchar,) = [c for c in found if c.new_value.endswith("fshort-wchar")]
    assert "m0 (wchar_t[8]), m3 (wchar_t)" in wchar.description


def test_arch_and_platform_conditions_are_checked_not_assumed():
    rec = _record("Opts", "long double", "std::vector<int>")
    aarch64 = _rules(hazard_findings(load_pack(), _snap(rec, machine="EM_AARCH64")))
    assert ("Opts", "hazard.long-double-in-layout.mlong-double") not in aarch64
    assert ("Opts", "hazard.libstdcxx-container-in-layout.glibcxx-debug") in aarch64
    unknown = _rules(hazard_findings(load_pack(), _snap(rec, machine="")))
    assert ("Opts", "hazard.long-double-in-layout.mlong-double") not in unknown
    opaque = _record("Opaque", "long double")
    opaque.is_opaque = True
    assert hazard_findings(load_pack(), _snap(opaque)) == []


def _no_baseline(tmp_path: Path, snap: AbiSnapshot):
    save_snapshot(snap, tmp_path / "c.json")
    out, md = tmp_path / "a.json", tmp_path / "a.md"
    res = CliRunner().invoke(
        main,
        [
            "compare",
            "--no-baseline",
            str(tmp_path / "c.json"),
            "-o",
            f"json={out}",
            "-o",
            f"markdown={md}",
        ],
    )
    return res, json.loads(out.read_text("utf-8")), md.read_text("utf-8")


def test_no_baseline_audit_reports_hazards_and_stays_advisory(tmp_path):
    snap = _snap(_record("Opts", "wchar_t", "std::deque<int>"), _record("Ok", "int"))
    res, doc, md = _no_baseline(tmp_path, snap)
    assert res.exit_code == 0, res.output
    validate_instance(doc, load_audit_report_schema())
    hazards = [f for f in doc["findings"] if f["kind"] == "build_config_layout_hazard"]
    assert {(f["symbol"], f["observed_value"]) for f in hazards} == {
        ("Opts", "hazard.wchar-in-layout.fshort-wchar"),
        ("Opts", "hazard.libstdcxx-container-in-layout.glibcxx-debug"),
    }
    assert all(f["candidate_side_enrichment"] for f in hazards)
    assert all(f["verdict"] == "COMPATIBLE_WITH_RISK" for f in hazards)
    assert "hazard.wchar-in-layout.fshort-wchar" in md


def test_no_baseline_audit_without_hazards_has_none(tmp_path):
    res, doc, _ = _no_baseline(tmp_path, _snap(_record("Ok", "int", "std::string")))
    assert res.exit_code == 0, res.output
    assert not [f for f in doc["findings"] if f["kind"] == "build_config_layout_hazard"]


def test_a_two_sided_compare_never_emits_a_hazard(tmp_path):
    old = _snap(_record("Opts", "wchar_t", "long double"))
    new = _snap(_record("Opts", "wchar_t", "long double"))
    save_snapshot(old, tmp_path / "old.json")
    save_snapshot(new, tmp_path / "new.json")
    out = tmp_path / "r.json"
    CliRunner().invoke(
        main,
        [
            "compare",
            str(tmp_path / "old.json"),
            str(tmp_path / "new.json"),
            "-o",
            f"json={out}",
        ],
    )
    doc = json.loads(out.read_text("utf-8"))
    assert "build_config_layout_hazard" not in json.dumps(doc)


def test_a_pe_candidate_gets_only_the_platform_free_rule():
    from abicheck.model.pe_facts import PeMetadata

    snap = _snap(
        _record("Opts", "wchar_t", "long double", "std::vector<int>"), machine=None
    )
    snap.pe = PeMetadata()
    assert _rules(hazard_findings(load_pack(), snap)) == {
        ("Opts", "hazard.wchar-in-layout.fshort-wchar")
    }


def test_a_rule_whose_predicates_are_unknown_reports_nothing():
    from abicheck.model.knowledge import parse_pack
    from abicheck.model.knowledge.rules import rules_digest

    raw = {
        "id": "hazard.unknown",
        "trigger": {"surface": {}},
        "conditions": {"surface_has": ["not_a_predicate"]},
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
    assert hazard_findings(pack, _snap(_record("Opts", "wchar_t"))) == []


def test_a_record_no_public_api_reaches_gets_no_hazard():
    """Only the public surface is linted: an unreferenced record with the same
    witnessed member stays silent, the referenced one is reported."""
    snap = _snap(_record("Opts", "wchar_t"), private=(_record("Hidden", "wchar_t"),))
    assert _rules(hazard_findings(load_pack(), snap)) == {
        ("Opts", "hazard.wchar-in-layout.fshort-wchar")
    }


@pytest.mark.parametrize(
    ("family", "version", "kept", "note"),
    [
        (CompilerFamily.GCC, "13.3.0", True, None),
        (CompilerFamily.CLANG, "18.1.3", True, None),
        (CompilerFamily.GCC, "15.1.0", True, "was not among the witnessed ones"),
        (CompilerFamily.UNKNOWN, None, True, "compiler or its version is not recorded"),
        (CompilerFamily.GCC, None, True, "compiler or its version is not recorded"),
        (CompilerFamily.MSVC, None, False, None),  # family alone rules it out
        (CompilerFamily.MSVC, "19.40", False, None),
    ],
)
def test_compiler_scope_filters_and_discloses(family, version, kept, note):
    """ADR-098 D8 on the lint: a compiler the rule does not declare gets no
    finding; a version outside the witnessed span or an unrecorded compiler
    is said in the finding, a witnessed one is not."""
    snap = _snap(_record("Opts", "wchar_t"))
    snap.build_mode = BuildMode(
        compiler_family=family,
        provenance=BuildModeProvenance(compiler_version=version),
    )
    found = [
        c
        for c in hazard_findings(load_pack(), snap)
        if c.new_value == "hazard.wchar-in-layout.fshort-wchar"
    ]
    assert bool(found) is kept
    if kept:
        text = found[0].description
        assert (
            (note in text)
            if note
            else ("witnessed ones" not in text and "not recorded" not in text)
        )


def test_negative_controls_were_measured_not_errors():
    """An unchanged probe is a negative control only if both builds ran: a
    recorded error is a compiler rejecting the option, never a control."""
    observations = json.loads(RECEIPT.read_text(encoding="utf-8"))["observations"]
    for o in observations:
        if "error" in o:
            assert o["changed"] is False and "with_flags" not in o
            assert any(m in o["error"][0] for m in _UNSUPPORTED_OPTION_MARKERS)
        else:
            assert "with_flags" in o, o["probe"]


@pytest.mark.parametrize(
    ("spelling", "identity", "found"),
    [
        ("vector<int>", "std::vector<int>", True),  # castxml: bare leaf + slot identity
        ("const vector<int>", "std::vector<int>", True),
        ("vector<int>[2]", "std::vector<int>", True),
        ("vector<int>", "mylib::vector<int>", False),  # a user template of that leaf
        ("vector<int>", None, False),  # no proof of what the leaf names
    ],
)
def test_container_spelled_as_castxml_writes_it(spelling, identity, found):
    """castxml spells a member by its bare leaf and records the record the slot
    names; the lint resolves the slot, never guesses from the leaf."""
    target = identity or "std::vector<int>"
    container = RecordType(
        name=target.rsplit("::", 1)[-1],
        qualified_name=target,
        kind="class",
        size_bits=192,
    )
    field = TypeField(name="tags", type=spelling, offset_bits=0)
    if identity is not None:
        field.type_identities_fact = Fact.present((identity,))
    holder = RecordType(name="Opts", kind="struct", size_bits=192, fields=[field])
    snap = _snap(holder, private=(container,))
    rules = _rules(hazard_findings(load_pack(), snap))
    assert (
        ("Opts", "hazard.libstdcxx-container-in-layout.glibcxx-debug") in rules
    ) is found
