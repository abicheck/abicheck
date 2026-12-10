"""ADR-098 slice 1: knowledge-pack shape, catalog validation, toolchain scope, export."""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import pytest

from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.observability import EvidenceSource
from abicheck.model.knowledge import (
    KnowledgePackError,
    ToolchainScope,
    load_pack,
    parse_pack,
    toolchain_scope,
    validate_pack,
)
from abicheck.model.knowledge.rules import parse_rule, rules_digest
from abiforge.run import knowledge_export

WITNESS = {"receipt": "r", "family": "gcc", "version": "13.3.0"}


def _rule(**over):
    rule = {
        "id": "t.rule",
        "trigger": {"flag_delta": {"flag": "-fexample"}},
        "predicts": ["FUNC_ADDED"],
        "observable_at": ["{B}"],
        "oracle": {"consumer_outcome": "none", "witnesses": [WITNESS]},
    }
    rule.update(over)
    return rule


def _pack(*rules):
    rules = list(rules)
    return {"schema_version": 1, "pack_digest": rules_digest(rules), "rules": rules}


def test_committed_pack_loads_validates_and_is_fresh():
    pack = load_pack()
    assert validate_pack(pack) == []
    assert knowledge_export.main(["--check"]) == 0


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"observable_at": ["{B,H,L3}"]}, "evidence atoms"),
        ({"observable_at": ["B,H"]}, "{...}"),
        (
            {"oracle": {"consumer_outcome": "none", "witnesses": []}},
            "without a witness",
        ),
        (
            {"oracle": {"consumer_outcome": "crash", "witnesses": [WITNESS]}},
            "consumer_outcome",
        ),
        ({"trigger": {"flag_delta": {}, "surface": {}}}, "exactly one"),
        ({"trigger": {"surface": {}}}, "surface_has"),
        ({"observable_at": []}, "needs observable_at"),
        ({"confidence": "high"}, "unknown keys"),
        (
            {"conditions": {"compiler": [{"family": "gcc", "min": "14", "max": "12"}]}},
            "min above max",
        ),
    ],
)
def test_loader_refuses_malformed_rules(over, message):
    with pytest.raises(
        KnowledgePackError, match=message.replace("{", r"\{").replace("}", r"\}")
    ):
        parse_rule(_rule(**over))


def test_pack_digest_must_match_rules():
    raw = _pack(_rule())
    raw["pack_digest"] = "0" * 16
    with pytest.raises(KnowledgePackError, match="regenerate"):
        parse_pack(raw)


def test_duplicate_ids_refused():
    with pytest.raises(KnowledgePackError, match="duplicate"):
        parse_pack(_pack(_rule(), _rule()))


def test_negative_rule_and_surface_trigger_accepted():
    negative = _rule(id="t.neg", predicts=[], observable_at=[])
    surface = _rule(
        id="t.surf", trigger={"surface": {}}, conditions={"surface_has": ["x"]}
    )
    pack = parse_pack(_pack(negative, surface))
    assert validate_pack(pack) == []
    assert (
        pack.by_id("t.surf").single_operand and not pack.by_id("t.neg").single_operand
    )


def test_unknown_kind_is_a_problem():
    pack = parse_pack(_pack(_rule(predicts=["SYMBOL_REMOVED"])))
    assert validate_pack(pack) == ["rule t.rule: SYMBOL_REMOVED is not a ChangeKind"]


# --- the no-widening invariant, exhaustively over the catalog -------------------

_ATOMS = [s.value for s in EvidenceSource]
_ALL_CONFIGS = [frozenset(c) for n in range(1, 4) for c in combinations(_ATOMS, n)]


def _unconditional_kinds():
    for kind in ChangeKind:
        meta = REGISTRY.get(kind)
        obs = getattr(meta, "observable_at", None)
        if isinstance(obs, tuple) and len(obs) == 1 and obs[0].condition is None:
            yield kind.name, obs[0].alternatives


@pytest.mark.parametrize(("name", "alternatives"), list(_unconditional_kinds()))
def test_validator_accepts_exactly_the_non_widening_configurations(name, alternatives):
    # Oracle: plain subset arithmetic over the declared alternatives, not the
    # catalog's own Observability.observes helper the validator calls.
    for cfg in _ALL_CONFIGS:
        spelled = "{" + ",".join(sorted(cfg)) + "}"
        pack = parse_pack(_pack(_rule(predicts=[name], observable_at=[spelled])))
        narrows = any({a.value for a in alt} <= cfg for alt in alternatives)
        assert (validate_pack(pack) == []) is narrows, (name, spelled)


# --- the worked rules in ADR-098 agree with the catalog ------------------------

ADR_WORKED_RULES = [
    _rule(
        id="gcc.fabi-version.vector-mangling",
        trigger={
            "flag_delta": {
                "flag": "-fabi-version",
                "from": "3",
                "to": ">=4",
                "unless": "-fabi-compat-version=3",
            }
        },
        conditions={
            "compiler": [{"family": "gcc"}],
            "platform": ["elf"],
            "surface_has": ["exported_vector_type_param"],
        },
        predicts=["FUNC_REMOVED", "FUNC_ADDED"],
        observable_at=["{B,H}", "{B,D}"],
    ),
    _rule(
        id="gcc.fabi-version.vector-mangling-with-alias",
        trigger={
            "flag_delta": {
                "flag": "-fabi-version",
                "from": "3",
                "to": ">=4",
                "with": "-fabi-compat-version=3",
            }
        },
        conditions={
            "compiler": [{"family": "gcc"}],
            "platform": ["elf"],
            "surface_has": ["exported_vector_type_param"],
        },
        predicts=["FUNC_ADDED"],
        observable_at=["{B}"],
    ),
    _rule(
        id="gcc.mabi.sysv-to-ms",
        trigger={"flag_delta": {"flag": "-mabi", "from": "sysv", "to": "ms"}},
        conditions={"compiler": [{"family": "gcc"}], "arch": ["x86_64"]},
        predicts=["CALLING_CONVENTION_CHANGED"],
        observable_at=["{B,D}", "{B,H,BD}"],
    ),
    _rule(
        id="gcc.fshort-enums.enum-width",
        trigger={"flag_delta": {"flag": "-fshort-enums"}},
        conditions={"surface_has": ["unfixed_enum_in_layout"]},
        predicts=["ENUM_UNDERLYING_SIZE_CHANGED", "TYPE_SIZE_CHANGED"],
        observable_at=["{B,D}"],
    ),
]


def test_adr_worked_rules_validate():
    assert validate_pack(parse_pack(_pack(*ADR_WORKED_RULES))) == []


def test_elf_floor_rejects_bare_binary_for_func_removed():
    bad = dict(ADR_WORKED_RULES[0], observable_at=["{B}"])  # without the alias
    assert any(
        "widens FUNC_REMOVED" in p for p in validate_pack(parse_pack(_pack(bad)))
    )


# --- toolchain scope (D8) -------------------------------------------------------


def _scoped(compilers, witnesses):
    return parse_rule(
        _rule(
            conditions={"compiler": compilers},
            oracle={"consumer_outcome": "none", "witnesses": witnesses},
        )
    )


GCC_12_14 = _scoped(
    [{"family": "gcc", "min": "11", "max": "15"}],
    [dict(WITNESS, version="12.3.0"), dict(WITNESS, version="14.2.0")],
)


@pytest.mark.parametrize(
    ("family", "version", "expected"),
    [
        ("gcc", (12, 3, 0), ToolchainScope.WITNESSED),
        ("gcc", (13, 1, 0), ToolchainScope.WITNESSED),
        ("gcc", (14, 2, 0), ToolchainScope.WITNESSED),
        ("gcc", (11, 4, 0), ToolchainScope.EXTRAPOLATED),
        ("gcc", (15, 1, 0), ToolchainScope.EXTRAPOLATED),
        ("gcc", (16, 0, 0), ToolchainScope.OUT_OF_SCOPE),
        ("gcc", (10, 5, 0), ToolchainScope.OUT_OF_SCOPE),
        ("clang", (18, 1, 3), ToolchainScope.OUT_OF_SCOPE),
        (None, None, ToolchainScope.UNKNOWN),
    ],
)
def test_toolchain_scope(family, version, expected):
    assert toolchain_scope(GCC_12_14, family, version) is expected


def test_rule_without_compiler_condition_is_toolchain_independent():
    assert (
        toolchain_scope(parse_rule(_rule()), "clang", (18,)) is ToolchainScope.WITNESSED
    )


# --- export ----------------------------------------------------------------------


@pytest.fixture
def receipts(tmp_path: Path) -> Path:
    (tmp_path / "camp").mkdir()
    (tmp_path / "camp" / "receipt.json").write_text(
        json.dumps(
            {
                "toolchains": {
                    "gcc13": "gcc (Ubuntu 13.3.0-6ubuntu2) 13.3.0",
                    "clang18": "clang version 18.1.3",
                }
            }
        )
    )
    return tmp_path


def _source(rid, witnesses, **extra):
    raw = _rule(id=rid, oracle={"consumer_outcome": "none", "witnesses": witnesses})
    raw.update(extra)
    return raw


def test_export_resolves_versions_from_receipts_and_drops_unwitnessed(receipts):
    source = [
        _source(
            "b.ok",
            [
                {"receipt": "camp", "toolchain": "clang18"},
                {"receipt": "camp", "toolchain": "gcc13"},
            ],
        ),
        _source("a.missing", [{"receipt": "camp", "toolchain": "gcc14"}]),
        _source(
            "c.cand", [{"receipt": "camp", "toolchain": "gcc13"}], status="candidate"
        ),
        _source("d.noreceipt", [{"receipt": "gone", "toolchain": "gcc13"}]),
    ]
    result = knowledge_export.export(source, receipts)
    assert result.candidates == ["c.cand"]
    assert [d.split(":")[0] for d in result.dropped] == ["a.missing", "d.noreceipt"]
    pack = parse_pack(result.pack)
    assert [r.id for r in pack.rules] == ["b.ok"]
    assert {(w.family, w.version) for w in pack.rules[0].witnesses} == {
        ("gcc", (13, 3, 0)),
        ("clang", (18, 1, 3)),
    }
    assert validate_pack(pack) == []


def test_export_is_deterministic(receipts):
    source = [
        _source(f"r{i}", [{"receipt": "camp", "toolchain": "gcc13"}]) for i in (2, 1, 3)
    ]
    a = knowledge_export.render(knowledge_export.export(source, receipts).pack)
    b = knowledge_export.render(
        knowledge_export.export(list(reversed(source)), receipts).pack
    )
    assert a == b
