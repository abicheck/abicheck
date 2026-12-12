"""ADR-098 slice 1: knowledge-pack shape, catalog validation, toolchain scope, export."""

from __future__ import annotations

import json
import re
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
    assert pack.by_id("t.surf").trigger_form == "surface"
    assert pack.by_id("t.neg").predicts == ()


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
        ("gcc", None, ToolchainScope.UNKNOWN),  # declared family, version unknown
        ("clang", None, ToolchainScope.OUT_OF_SCOPE),  # the family alone decides
        ("msvc", None, ToolchainScope.OUT_OF_SCOPE),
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


# --- malformed input, one refusal per structural rule ---------------------------


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("not a rule", "must be an object"),
        (_rule(id=""), "non-empty id"),
        (_rule(trigger={"flag_delta": "x"}), "trigger body"),
        (_rule(conditions={"color": ["x"]}), "conditions take"),
        (_rule(conditions={"platform": "elf"}), "list of strings"),
        (_rule(conditions={"compiler": "gcc"}), "expected a list"),
        (_rule(conditions={"compiler": [{"family": "gcc", "x": 1}]}), "family/min/max"),
        (_rule(conditions={"compiler": [{"min": "1"}]}), "family is required"),
        (
            _rule(conditions={"compiler": [{"family": "gcc", "min": "13.x"}]}),
            "dotted numeric",
        ),
        (
            _rule(oracle={"consumer_outcome": "none", "witnesses": "w"}),
            "expected a list",
        ),
        (
            _rule(oracle={"consumer_outcome": "none", "witnesses": [{"receipt": "r"}]}),
            "receipt/family/version",
        ),
        (_rule(oracle={"consumer_outcome": "none"}), "oracle takes"),
        (_rule(predicts="FUNC_ADDED"), "list of strings"),
        (_rule(observable_at=["{}"]), "empty evidence"),
        (_rule(remedy=3), "remedy must be a string"),
    ],
)
def test_loader_refuses_each_structural_violation(raw, message):
    with pytest.raises(KnowledgePackError, match=re.escape(message)):
        parse_rule(raw)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "pack takes"),
        ({"schema_version": 1, "rules": []}, "pack takes"),
        (
            {"schema_version": 2, "pack_digest": rules_digest([]), "rules": []},
            "schema_version",
        ),
        (
            {"schema_version": 1, "pack_digest": "x", "rules": {}},
            "rules must be a list",
        ),
    ],
)
def test_pack_level_refusals(raw, message):
    with pytest.raises(KnowledgePackError, match=message):
        parse_pack(raw)


def test_by_id_unknown_raises():
    with pytest.raises(KeyError):
        parse_pack(_pack(_rule())).by_id("absent")


# --- condition filtering against conditional catalog entries -------------------


def _conditional(axis, universe):
    """A kind whose observability entries all restrict *axis* to a strict subset of *universe*."""
    for kind in ChangeKind:
        obs = getattr(REGISTRY.get(kind), "observable_at", None)
        if (
            isinstance(obs, tuple)
            and obs
            and all(
                o.condition is not None and getattr(o.condition, axis) is not None
                for o in obs
            )
        ):
            allowed = {v.value for o in obs for v in getattr(o.condition, axis)}
            if allowed < universe:
                return kind.name, allowed
    pytest.skip(f"no catalog kind restricted on {axis}")


@pytest.mark.parametrize(
    ("axis", "universe"),
    [("platform", {"elf", "pe", "macho"}), ("arch", {"x86_64", "aarch64"})],
)
def test_rule_outside_every_catalog_condition_is_unobservable(axis, universe):
    name, allowed = _conditional(axis, universe)
    outside = sorted(universe - allowed)
    rule = _rule(
        predicts=[name],
        observable_at=["{B,D,H,BD,S,G}"],
        conditions={axis: [outside[0]]},
    )
    assert validate_pack(parse_pack(_pack(rule))) == [
        f"rule t.rule: {name} is not observable under the rule's conditions"
        f" on {outside[0]}"
    ]
    inside = _rule(
        predicts=[name],
        observable_at=["{B,D,H,BD,S,G}"],
        conditions={axis: [sorted(allowed)[0]]},
    )
    assert validate_pack(parse_pack(_pack(inside))) == []


@pytest.mark.parametrize("axis", ["platform", "arch"])
def test_unknown_condition_value_is_a_problem(axis):
    rule = _rule(conditions={axis: ["vax"]})
    assert validate_pack(parse_pack(_pack(rule))) == [
        f"rule t.rule: unknown {axis} 'vax'"
    ]


def test_kind_without_catalog_entry_or_observability(monkeypatch):
    from abicheck.model.change_catalog.observability import UNCLASSIFIED
    from abicheck.model.knowledge import validation

    class _Meta:
        observable_at = UNCLASSIFIED

    pack = parse_pack(_pack(_rule()))
    monkeypatch.setattr(validation.REGISTRY, "get", lambda kind: None)
    assert validate_pack(pack) == ["rule t.rule: FUNC_ADDED has no catalog entry"]
    monkeypatch.setattr(validation.REGISTRY, "get", lambda kind: _Meta())
    assert validate_pack(pack) == [
        "rule t.rule: FUNC_ADDED has no declared observable_at"
    ]


# --- review round 3: per-cell validation and strict field types -------------


def test_every_named_platform_must_observe_the_configuration():
    """A rule naming several platforms is checked on each, not on any one.

    Oracle: the catalog's own conditional entries, read directly; a kind
    restricted to a platform subset must be refused when the rule also names
    a platform outside that subset.
    """
    universe = {"elf", "pe", "macho"}
    name, allowed = _conditional("platform", universe)
    outside = sorted(universe - allowed)[0]
    inside = sorted(allowed)[0]
    rule = _rule(
        predicts=[name],
        observable_at=["{B,D,H,BD,S,G}"],
        conditions={"platform": [inside, outside]},
    )
    problems = validate_pack(parse_pack(_pack(rule)))
    assert problems == [
        f"rule t.rule: {name} is not observable under the rule's conditions"
        f" on {outside}"
    ]


@pytest.mark.parametrize(
    "witness",
    [
        {"receipt": None, "family": "gcc", "version": "13"},
        {"receipt": "r", "family": None, "version": "13"},
        {"receipt": "r", "family": "gcc", "version": 13},
        {"receipt": "", "family": "gcc", "version": "13"},
        {"receipt": "r", "family": "gcc", "version": "13", "probe": 1},
    ],
)
def test_witness_fields_must_be_strings(witness):
    raw = _rule()
    raw["oracle"]["witnesses"] = [witness]
    with pytest.raises(KnowledgePackError):
        parse_rule(raw)


@pytest.mark.parametrize(
    "compiler",
    [
        {"family": "gcc", "min": 13},
        {"family": "gcc", "max": 14.0},
        {"family": "gcc", "min": ["13"]},
        {"family": "gcc", "max": {"v": "14"}},
    ],
)
def test_compiler_bounds_must_be_strings(compiler):
    raw = _rule()
    raw.setdefault("conditions", {})["compiler"] = [compiler]
    with pytest.raises(KnowledgePackError):
        parse_rule(raw)


@pytest.mark.parametrize("outcome", [[], {}, 1, None])
def test_unhashable_or_non_string_outcome_is_refused(outcome):
    raw = _rule()
    raw["oracle"]["consumer_outcome"] = outcome
    with pytest.raises(KnowledgePackError):
        parse_rule(raw)


@pytest.mark.parametrize(
    ("lo", "hi", "reversed_"),
    [
        ("12.3", "12", False),
        ("12", "12.3", False),
        ("12", "12", False),
        ("12.5", "12.3", True),
        ("14", "12", True),
        ("14", "12.9", True),
    ],
)
def test_range_check_matches_scope_semantics(lo, hi, reversed_):
    """Oracle: a range is empty iff no version in a dense grid is in scope."""
    raw = _rule()
    raw.setdefault("conditions", {})["compiler"] = [
        {"family": "gcc", "min": lo, "max": hi}
    ]
    grid = [(a, b, c) for a in range(10, 16) for b in range(10) for c in range(3)]
    if reversed_:
        with pytest.raises(KnowledgePackError):
            parse_rule(raw)
        return
    rule = parse_rule(raw)
    assert any(
        toolchain_scope(rule, "gcc", v) is not ToolchainScope.OUT_OF_SCOPE for v in grid
    )


def test_parse_version_refuses_hashable_non_strings():
    from abicheck.model.knowledge.rules import parse_version

    with pytest.raises(KnowledgePackError):
        parse_version(13)  # type: ignore[arg-type]
