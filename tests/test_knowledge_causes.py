"""Probable causes (ADR-098 D5, schema 7.15): a ``finding_signature`` rule
links the findings the comparison recorded to a witnessed cause.

The re-mangled exports come from ``test_glibcxx_dual_abi_detector._REAL``,
real g++ 13 output under both ``_GLIBCXX_USE_CXX11_ABI`` values, so which
findings a flip explains is decided by the compiler's names, not by the
matcher under test.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind
from abicheck.cli import main
from abicheck.compare.knowledge_causes import (
    SHAPES,
    match_default_visibility_hidden,
    match_glibcxx_dual_abi,
    match_rtti_dropped,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.observability import EvidenceSource
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.knowledge import load_pack, parse_pack
from abicheck.model.knowledge.rules import rules_digest
from abicheck.policy.knowledge_causes import probable_causes
from abicheck.report.knowledge_markdown import render_knowledge_section
from abicheck.report.policy_facts import knowledge_for
from abicheck.schemas import load_compare_report_schema
from abicheck.serialization import save_snapshot
from tests.schema_validation import validate_instance
from tests.unit.compare.test_glibcxx_dual_abi_detector import (
    _CXX11,
    _OLD,
    _REAL,
    _fn,
    _side,
    _snap,
    needs_demangler,
)

_RULE = "cxx.glibcxx-dual-abi.remangle"
_UNRELATED_OLD = ("drop", "_ZN3lib4dropEi")
_UNRELATED_NEW = ("give", "_ZN3lib4giveEi")

#: Every evidence atom: these tests pin shapes and scope, not evidence gating.
_FULL = frozenset(EvidenceSource)


def _causes(pack, recorded, platforms, *rest):
    return probable_causes(pack, recorded, platforms, _FULL, *rest)


def _pair(old_abi: int, new_abi: int):
    old = _snap(functions=_side(_REAL, old_abi) + [_fn(*_UNRELATED_OLD)])
    new = _snap(functions=_side(_REAL, new_abi) + [_fn(*_UNRELATED_NEW)])
    old.elf, new.elf = ElfMetadata(), ElfMetadata()
    return old, new


def _cause(knowledge: dict) -> dict:
    (entry,) = [c for c in knowledge["probable_causes"] if c["rule"] == _RULE]
    return entry


def test_every_signature_rule_names_a_known_shape():
    rules = [r for r in load_pack().rules if r.trigger_form == "finding_signature"]
    assert rules
    for rule in rules:
        assert rule.trigger["shape"] in SHAPES, rule.id


@needs_demangler
@pytest.mark.parametrize(
    ("old_abi", "new_abi"), [(_CXX11, _OLD), (_OLD, _CXX11)], ids=["1to0", "0to1"]
)
def test_a_flip_explains_exactly_the_exports_it_re_mangled(old_abi, new_abi):
    result = compare(*_pair(old_abi, new_abi))
    cause = _cause(knowledge_for(result))
    symbols = {f["symbol"] for f in cause["findings"]}
    old_col, new_col = (1, 2) if old_abi == _CXX11 else (2, 1)
    re_mangled = {r[old_col] for r in _REAL} | {r[new_col] for r in _REAL}
    recorded = {
        c.symbol
        for c in [*result.changes, *result.redundant_changes]
        if c.symbol in re_mangled
    }
    # Every recorded finding on a re-mangled export is explained ...
    assert recorded and recorded <= symbols
    # ... the unrelated removal and addition are not ...
    assert not {_UNRELATED_OLD[1], _UNRELATED_NEW[1]} & symbols
    # ... the anchor comes first, and the flip's other names are linked.
    assert cause["findings"][0]["kind"] == "GLIBCXX_DUAL_ABI_CHANGED"
    kinds = {f["kind"] for f in cause["findings"]}
    assert {"ABI_TAG_CHANGED", "GLIBCXX_DUAL_ABI_FLIP_DETECTED"} <= kinds
    assert cause["consumer_outcome"] == "link_failure"
    assert "_GLIBCXX_USE_CXX11_ABI" in cause["remedy"]
    assert cause["toolchain_scope"] == "unknown"


def _change(kind: ChangeKind, symbol: str, **kw) -> Change:
    return Change(kind=kind, symbol=symbol, description="d", **kw)


@pytest.mark.parametrize(
    ("old", "new", "explained"),
    [
        ("cxx11", "(none)", True),
        ("(none)", "cxx11", True),
        ("cxx11, v2", "v2", True),
        ("v1", "v2", False),
        ("cxx11", "cxx11, v2", False),
    ],
)
def test_only_a_tag_change_that_flips_cxx11_is_explained(old, new, explained):
    anchor = _change(ChangeKind.GLIBCXX_DUAL_ABI_CHANGED, "<glibcxx-dual-abi>")
    tag = _change(ChangeKind.ABI_TAG_CHANGED, "f", old_value=old, new_value=new)
    (group,) = match_glibcxx_dual_abi([anchor, tag])
    assert (tag in group) is explained


def test_no_anchor_means_no_cause_and_input_is_untouched():
    changes = [_change(ChangeKind.FUNC_REMOVED, _REAL[0][1])]
    before = list(changes)
    assert match_glibcxx_dual_abi(changes) == []
    assert changes == before


def _anchor_only() -> list[Change]:
    return [_change(ChangeKind.GLIBCXX_DUAL_ABI_CHANGED, "<glibcxx-dual-abi>")]


def test_platform_and_compiler_conditions_filter_causes():
    pack = load_pack()
    assert [c["rule"] for c in _causes(pack, _anchor_only(), frozenset({"elf"}))] == [
        _RULE
    ]
    assert _causes(pack, _anchor_only(), frozenset({"pe"})) == []
    assert _causes(pack, _anchor_only(), frozenset({"elf"}), ("msvc", (19, 3))) == []
    (gcc,) = _causes(pack, _anchor_only(), frozenset({"elf"}), ("gcc", (13, 3, 0)))
    assert gcc["toolchain_scope"] == "witnessed"
    (newer,) = _causes(pack, _anchor_only(), frozenset({"elf"}), ("gcc", (15, 1)))
    assert newer["toolchain_scope"] in {"witnessed", "extrapolated"}


#: A representative finding set per cause rule, each matching its shape.
_SHAPE_INPUTS = {
    "cxx.glibcxx-dual-abi.remangle": lambda: _anchor_only(),
    "symbols.default-visibility-hidden.unexported": lambda: [
        _change(ChangeKind.FUNC_VISIBILITY_CHANGED, "a"),
        _change(ChangeKind.FUNC_VISIBILITY_CHANGED, "b"),
    ],
    "cxx.rtti-dropped.typeinfo-exports": lambda: [
        _change(ChangeKind.VAR_REMOVED_ELF_ONLY, "_ZTI5Shape"),
        _change(ChangeKind.VAR_REMOVED_ELF_ONLY, "_ZTS5Shape"),
    ],
    "symbols.undeclared-exports.removed": lambda: [
        _change(ChangeKind.FUNC_REMOVED_ELF_ONLY, "detail_a"),
        _change(ChangeKind.VAR_REMOVED_ELF_ONLY, "detail_b"),
    ],
}


def test_every_cause_rule_has_a_matching_input():
    signature = {
        r.id for r in load_pack().rules if r.trigger_form == "finding_signature"
    }
    assert signature == set(_SHAPE_INPUTS)


@pytest.mark.parametrize("rule_id", sorted(_SHAPE_INPUTS))
def test_an_intel_icx_build_keeps_each_cause_as_extrapolated(rule_id):
    """Intel oneAPI icx is clang-based and links against the same ELF and
    libstdc++ ABI; no cause rule is witnessed on it, so a cause on an
    icx-built binary is kept and marked ``extrapolated``, never dropped."""
    causes = _causes(
        load_pack(),
        _SHAPE_INPUTS[rule_id](),
        frozenset({"elf"}),
        ("icx", (2026, 2, 0)),
    )
    (cause,) = [c for c in causes if c["rule"] == rule_id]
    assert cause["toolchain_scope"] == "extrapolated"


@pytest.mark.parametrize("rule_id", sorted(_SHAPE_INPUTS))
def test_cause_scope_follows_the_witnessed_and_declared_families(rule_id):
    """Negative controls for the icx case: a witnessed clang build reads
    ``witnessed`` and an undeclared family (msvc) drops the cause."""

    def scope(toolchain):
        causes = _causes(
            load_pack(), _SHAPE_INPUTS[rule_id](), frozenset({"elf"}), toolchain
        )
        return [c["toolchain_scope"] for c in causes if c["rule"] == rule_id]

    assert scope(("clang", (18, 1, 3))) == ["witnessed"]
    assert scope(("msvc", (19, 40, 0))) == []


def _cli_compare(tmp_path: Path, old, new):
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
    return res, json.loads(out.read_text("utf-8")), md.read_text("utf-8")


@needs_demangler
def test_causes_reach_the_report_and_never_change_findings_or_verdict(
    tmp_path, monkeypatch
):
    old, new = _pair(_CXX11, _OLD)
    res_with, with_pack, md = _cli_compare(tmp_path, old, new)
    validate_instance(with_pack, load_compare_report_schema())
    assert (
        _cause(with_pack["knowledge"])["findings"][0]["symbol"] == "<glibcxx-dual-abi>"
    )
    assert "## Probable causes" in md and f"`{_RULE}`" in md

    empty = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest([]), "rules": []}
    )
    import abicheck.report.policy_facts as pf

    monkeypatch.setattr(pf, "load_pack", lambda: empty)
    res_without, without, md_without = _cli_compare(tmp_path, old, new)
    assert "knowledge" not in without
    assert res_with.exit_code == res_without.exit_code
    with_pack.pop("knowledge")
    for doc in (with_pack, without):  # wall-clock timing differs per run
        doc.get("evidence_metrics", {}).pop("extractor.duration_seconds", None)
    assert with_pack == without
    assert "## Probable causes" not in md_without


def test_markdown_lists_at_most_five_findings_and_escapes_cells():
    findings = [{"kind": "FUNC_REMOVED", "symbol": f"f|{i}"} for i in range(7)]
    lines = render_knowledge_section(
        {
            "probable_causes": [
                {
                    "rule": _RULE,
                    "findings": findings,
                    "consumer_outcome": "link_failure",
                    "remedy": "a|b",
                    "toolchain_scope": "extrapolated",
                }
            ]
        }
    )
    (row,) = [line for line in lines if line.startswith(f"| `{_RULE}`")]
    assert "7: " in row and "and 2 more" in row and "f\\|5" not in row
    assert "(compiler version not witnessed)" in row
    assert "fail to link" in row and "a\\|b" in row
    assert render_knowledge_section({"probable_causes": []}) == []


# --- default_visibility_hidden ----------------------------------------------

_VIS_RULE = "symbols.default-visibility-hidden.unexported"


@pytest.mark.parametrize(
    ("hidden", "grouped"),
    [
        ((), False),
        (("f1",), False),  # one hidden function: an ordinary deliberate change
        (("f1", "f1"), False),  # two findings, one symbol
        (("f1", "f2"), True),
        (("f1", "f2", "f3"), True),
    ],
)
def test_visibility_shape_needs_several_declared_symbols_unexported(hidden, grouped):
    recorded = [_change(ChangeKind.FUNC_VISIBILITY_CHANGED, s) for s in hidden]
    groups = SHAPES["default_visibility_hidden"](recorded)
    assert bool(groups) is grouped
    if grouped:
        assert {c.symbol for c in groups[0]} == set(hidden)


def test_visibility_shape_takes_companions_on_the_same_symbols_only():
    recorded = [
        _change(ChangeKind.FUNC_VISIBILITY_CHANGED, "f2"),
        _change(ChangeKind.VAR_VISIBILITY_CHANGED, "gv"),
        _change(ChangeKind.PUBLIC_NOT_EXPORTED, "gv"),
        _change(ChangeKind.PUBLIC_NOT_EXPORTED, "other"),
        _change(ChangeKind.FUNC_REMOVED, "f2"),  # not a companion kind
        _change(ChangeKind.FUNC_REMOVED_ELF_ONLY, "f2"),
    ]
    (group,) = SHAPES["default_visibility_hidden"](recorded)
    assert [(c.kind, c.symbol) for c in group] == [
        (ChangeKind.FUNC_VISIBILITY_CHANGED, "f2"),
        (ChangeKind.VAR_VISIBILITY_CHANGED, "gv"),
        (ChangeKind.PUBLIC_NOT_EXPORTED, "gv"),
        (ChangeKind.FUNC_REMOVED_ELF_ONLY, "f2"),
    ]


def test_visibility_cause_is_elf_only():
    recorded = [_change(ChangeKind.FUNC_VISIBILITY_CHANGED, s) for s in ("a", "b")]
    pack = load_pack()
    elf = [c["rule"] for c in _causes(pack, recorded, frozenset({"elf"}))]
    pe = [c["rule"] for c in _causes(pack, recorded, frozenset({"pe"}))]
    assert _VIS_RULE in elf
    assert _VIS_RULE not in pe


# --- the visibility grouping primitive, over an exhaustive small domain ------

_LOST_EXPORT = (ChangeKind.FUNC_VISIBILITY_CHANGED, ChangeKind.VAR_VISIBILITY_CHANGED)
_COMPANION = (
    ChangeKind.PUBLIC_NOT_EXPORTED,
    ChangeKind.FUNC_REMOVED_ELF_ONLY,
    ChangeKind.VAR_REMOVED_ELF_ONLY,
)
_DOMAIN = [
    _change(kind, sym)
    for kind in (*_LOST_EXPORT, *_COMPANION, ChangeKind.FUNC_REMOVED)
    for sym in ("a", "b", "c")
]
_INPUTS = [
    list(combo) for n in range(4) for combo in itertools.combinations(_DOMAIN, n)
]


class TestVisibilityGroupingProperties:
    """``match_default_visibility_hidden`` against an oracle written from the
    rule's definition, over every input of up to three findings."""

    @staticmethod
    def _oracle(recorded: list[Change]) -> list[tuple[str, str]] | None:
        lost = {c.symbol for c in recorded if c.kind in _LOST_EXPORT}
        if len(lost) < 2:
            return None
        return sorted(
            (c.kind.value, c.symbol)
            for c in recorded
            if c.kind in _LOST_EXPORT or (c.kind in _COMPANION and c.symbol in lost)
        )

    @pytest.mark.parametrize("recorded", _INPUTS)
    def test_matches_the_oracle(self, recorded):
        groups = match_default_visibility_hidden(recorded)
        expected = self._oracle(recorded)
        if expected is None:
            assert groups == []
            return
        (group,) = groups
        assert sorted((c.kind.value, c.symbol) for c in group) == expected

    @pytest.mark.parametrize("recorded", _INPUTS)
    def test_input_is_left_untouched(self, recorded):
        before = [(c.kind, c.symbol) for c in recorded]
        match_default_visibility_hidden(recorded)
        assert [(c.kind, c.symbol) for c in recorded] == before

    @pytest.mark.parametrize(
        "kinds",
        [
            (ChangeKind.FUNC_VISIBILITY_CHANGED, ChangeKind.FUNC_VISIBILITY_CHANGED),
            (ChangeKind.VAR_VISIBILITY_CHANGED, ChangeKind.VAR_VISIBILITY_CHANGED),
            (ChangeKind.FUNC_VISIBILITY_CHANGED, ChangeKind.VAR_VISIBILITY_CHANGED),
        ],
    )
    def test_functions_and_variables_count_alike(self, kinds):
        recorded = [_change(k, s) for k, s in zip(kinds, ("x", "y"), strict=True)]
        assert len(match_default_visibility_hidden(recorded)) == 1

    def test_one_symbol_reported_twice_is_still_one(self):
        recorded = [_change(ChangeKind.FUNC_VISIBILITY_CHANGED, "x")] * 2
        assert match_default_visibility_hidden(recorded) == []


# --- rtti_dropped ------------------------------------------------------------

#: What a release did to one class's Itanium special names, and which of
#: them the comparison then reports removed.
_CLASS_STATES = {
    "kept": (),
    "rtti_off": ("_ZTI", "_ZTS"),
    "class_gone": ("_ZTI", "_ZTS", "_ZTV"),
    "name_only": ("_ZTS",),
}


def _class_removals(states: dict[str, str]) -> list[Change]:
    return [
        _change(ChangeKind.VAR_REMOVED_ELF_ONLY, f"{prefix}{name}")
        for name, state in states.items()
        for prefix in _CLASS_STATES[state]
    ]


@pytest.mark.parametrize(
    "combo",
    list(itertools.product(_CLASS_STATES, repeat=3)),
    ids=lambda c: "-".join(c),
)
def test_rtti_dropped_explains_typeinfo_lost_by_still_polymorphic_classes(combo):
    """Exhaustive over three classes and four fates each. Oracle, read off the
    fates: a class whose vtable is still exported but whose typeinfo left is
    an RTTI loss; the cause fires iff some class lost its ``_ZTI`` that way,
    and explains exactly the typeinfo removals of classes that kept their
    vtable."""
    states = dict(zip(("1A", "1B", "1C"), combo, strict=True))
    groups = match_rtti_dropped(_class_removals(states))
    fires = "rtti_off" in combo
    assert len(groups) == int(fires)
    if fires:
        expected = {
            f"{prefix}{name}"
            for name, state in states.items()
            if state in ("rtti_off", "name_only")
            for prefix in _CLASS_STATES[state]
        }
        assert {c.symbol for c in groups[0]} == expected
        assert groups[0][0].symbol.startswith("_ZTI")


def test_rtti_dropped_ignores_imports_alone():
    recorded = [
        _change(
            ChangeKind.IMPORTED_SYMBOL_REMOVED,
            "_ZTVN10__cxxabiv117__class_type_infoE",
        )
    ]
    assert match_rtti_dropped(recorded) == []
