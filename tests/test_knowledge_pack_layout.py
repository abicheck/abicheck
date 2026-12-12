"""ADR-098 slice 2: layout switches and the dual-ABI rule come from the witnessed pack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from abicheck.compare.layout_build_config import (
    LAYOUT_KINDS,
    LAYOUT_SWITCHES,
    UNWITNESSED_LAYOUT_SWITCHES,
)
from abicheck.model.knowledge import (
    KnowledgePackError,
    flag_spellings,
    load_pack,
    parse_pack,
)
from abicheck.model.knowledge.rules import parse_rule, rules_digest
from abiforge.run import knowledge_export, knowledge_witness

#: ADR-095's hand-written list before the migration. D7 requires the derived
#: set to be identical, so every existing finding and golden stays byte-identical.
PRE_MIGRATION_LAYOUT_SWITCHES = frozenset(
    {
        "-fpack-struct",
        "-fshort-enums",
        "-fno-short-enums",
        "-mms-bitfields",
        "-mno-ms-bitfields",
        "-malign-double",
        "-mno-align-double",
    }
)

RECEIPT = (
    Path(__file__).resolve().parent.parent
    / "abiforge"
    / "receipts"
    / "knowledge"
    / "receipt.json"
)


#: Switches added once their layout effect was witnessed (ADR-098 slice 4
#: expansion): a header parse that received one is not assuming the default
#: layout either, so it must not be reported as layout-unverified.
NEWLY_WITNESSED_LAYOUT_SWITCHES = frozenset(
    {
        "-fshort-wchar",
        "-fno-short-wchar",
        "-mlong-double-64",
        "-mlong-double-80",
        "-mlong-double-128",
        "-D_GLIBCXX_DEBUG",
    }
)


def test_layout_switches_keep_the_migrated_set_and_add_only_witnessed_ones():
    assert LAYOUT_SWITCHES == (
        PRE_MIGRATION_LAYOUT_SWITCHES | NEWLY_WITNESSED_LAYOUT_SWITCHES
    )


@pytest.mark.parametrize(
    "arg",
    ["-fshort-wchar", "-mlong-double-64", "-D_GLIBCXX_DEBUG", "-D_GLIBCXX_DEBUG=1"],
)
def test_a_header_parse_given_a_newly_witnessed_switch_is_not_layout_unverified(arg):
    from abicheck.compare.layout_build_config import layout_config_unverified
    from abicheck.model import AbiSnapshot

    def snap(args: tuple[str, ...]) -> AbiSnapshot:
        return AbiSnapshot(
            library="l", version="1", from_headers=True, ast_compile_args=args
        )

    assert layout_config_unverified(snap(()), snap(()))
    assert not layout_config_unverified(snap((arg,)), snap(()))


def test_every_layout_switch_is_witnessed_or_listed_as_residue():
    witnessed = flag_spellings(load_pack(), LAYOUT_KINDS)
    assert witnessed | UNWITNESSED_LAYOUT_SWITCHES == LAYOUT_SWITCHES
    assert not witnessed & UNWITNESSED_LAYOUT_SWITCHES


def test_each_layout_rule_is_witnessed_by_a_changed_probe_in_the_receipt():
    # Oracle: the raw receipt, read directly, not the exporter's resolver.
    observations = json.loads(RECEIPT.read_text(encoding="utf-8"))["observations"]
    changed = {(o["toolchain"], o["probe"]) for o in observations if o["changed"]}
    for rule in load_pack().rules:
        assert rule.witnesses, rule.id
        for w in rule.witnesses:
            assert (f"{w.family}{w.version[0]}", w.probe) in changed, (rule.id, w)


def test_residue_switch_is_recorded_as_no_effect_on_this_host():
    observations = json.loads(RECEIPT.read_text(encoding="utf-8"))["observations"]
    align = [o for o in observations if o["probe"] == "malign-double"]
    assert align and not any(o["changed"] for o in align)


def test_dual_abi_rule_names_its_matcher_and_link_failure():
    rule = load_pack().by_id("cxx.glibcxx-dual-abi.remangle")
    assert rule.trigger_form == "finding_signature"
    assert rule.trigger["shape"] == "glibcxx_dual_abi"
    assert rule.predicts == ("GLIBCXX_DUAL_ABI_CHANGED",)
    assert rule.consumer_outcome == "link_failure"


# --- flag_spellings ----------------------------------------------------------------

_W = {"receipt": "r", "family": "gcc", "version": "13.3.0"}


def _flag_rule(rid, flag, spellings, predicts):
    return {
        "id": rid,
        "trigger": {"flag_delta": {"flag": flag, "spellings": spellings}},
        "predicts": predicts,
        "observable_at": ["{B,D}"] if predicts else [],
        "oracle": {"consumer_outcome": "none", "witnesses": [_W]},
    }


@pytest.mark.parametrize(
    ("rules", "kinds", "expected"),
    [
        ([], {"TYPE_SIZE_CHANGED"}, set()),
        (
            [_flag_rule("a", "-fa", ["-fa", "-fno-a"], ["TYPE_SIZE_CHANGED"])],
            {"TYPE_SIZE_CHANGED"},
            {"-fa", "-fno-a"},
        ),
        (
            [_flag_rule("a", "-fa", ["-fa"], ["TYPE_SIZE_CHANGED"])],
            {"FUNC_ADDED"},
            set(),
        ),
        ([_flag_rule("a", "-fa", ["-fa"], [])], {"TYPE_SIZE_CHANGED"}, set()),
        (
            [
                _flag_rule("a", "-fa", ["-fa"], ["TYPE_SIZE_CHANGED"]),
                _flag_rule(
                    "b", "-fb", ["-fb", "-fno-b"], ["ENUM_UNDERLYING_SIZE_CHANGED"]
                ),
                _flag_rule("c", "-fc", ["-fc"], ["FUNC_ADDED"]),
            ],
            {"TYPE_SIZE_CHANGED", "ENUM_UNDERLYING_SIZE_CHANGED"},
            {"-fa", "-fb", "-fno-b"},
        ),
    ],
)
def test_flag_spellings(rules, kinds, expected):
    pack = parse_pack(
        {"schema_version": 1, "pack_digest": rules_digest(rules), "rules": rules}
    )
    assert flag_spellings(pack, frozenset(kinds)) == expected


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({}, "needs a flag"),
        ({"flag": "fpack"}, "needs a flag"),
        ({"flag": "-fa", "spellings": ["-fb"]}, "include the flag"),
        ({"flag": "-fa", "spellings": "-fa"}, "include the flag"),
        ({"flag": "-fa", "spellings": ["-fa", "x"]}, "include the flag"),
    ],
)
def test_flag_delta_body_refusals(body, message):
    raw = _flag_rule("a", "-fa", ["-fa"], [])
    raw["trigger"] = {"flag_delta": body}
    with pytest.raises(KnowledgePackError, match=message):
        parse_rule(raw)


def test_witness_probe_is_kept_and_extra_keys_refused():
    raw = _flag_rule("a", "-fa", ["-fa"], [])
    raw["oracle"]["witnesses"] = [dict(_W, probe="p")]
    assert parse_rule(raw).witnesses[0].probe == "p"
    raw["oracle"]["witnesses"] = [dict(_W, note="x")]
    with pytest.raises(KnowledgePackError, match="receipt/family/version"):
        parse_rule(raw)


# --- exporter probe check -----------------------------------------------------------


@pytest.fixture
def receipts(tmp_path: Path) -> Path:
    (tmp_path / "k").mkdir()
    (tmp_path / "k" / "receipt.json").write_text(
        json.dumps(
            {
                "toolchains": {"gcc13": "gcc 13.3.0"},
                "observations": [
                    {"toolchain": "gcc13", "probe": "on", "changed": True},
                    {"toolchain": "gcc13", "probe": "off", "changed": False},
                ],
            }
        )
    )
    return tmp_path


@pytest.mark.parametrize(
    ("probe", "kept"),
    [("on", True), ("off", False), ("absent", False)],
)
def test_exporter_requires_a_changed_observation(receipts, probe, kept):
    raw = _flag_rule("a", "-fa", ["-fa"], [])
    raw["oracle"]["witnesses"] = [
        {"receipt": "k", "toolchain": "gcc13", "probe": probe}
    ]
    result = knowledge_export.export([raw], receipts)
    assert ([r["id"] for r in result.pack["rules"]] == ["a"]) is kept
    assert bool(result.dropped) is not kept


# --- compiler-version matrix (D8) -------------------------------------------------


def _matrix_receipts(tmp: Path, changed: dict[str, bool]) -> Path:
    banners = {
        "gcc10": "gcc-10 (Ubuntu 10.5.0-4ubuntu2.1) 10.5.0",
        "gcc12": "gcc-12 (Ubuntu 12.4.0-2ubuntu1~24.04.1) 12.4.0",
        "gcc14": "gcc-14 (Ubuntu 14.2.0-4ubuntu2~24.04.1) 14.2.0",
        "clang19": "Ubuntu clang version 19.1.1 (1ubuntu1~24.04.2)",
    }
    (tmp / "m").mkdir()
    (tmp / "m" / "receipt.json").write_text(
        json.dumps(
            {
                "toolchains": {k: banners[k] for k in changed},
                "observations": [
                    {"toolchain": k, "probe": "p", "changed": v}
                    for k, v in changed.items()
                ],
            }
        )
    )
    return tmp


def _family_rule() -> dict:
    raw = _flag_rule("a", "-fa", ["-fa"], [])
    raw["oracle"]["witnesses"] = [{"receipt": "m", "family": "gcc", "probe": "p"}]
    return raw


@pytest.mark.parametrize(
    ("changed", "versions"),
    [
        # every version saw it: the span is all of them
        (
            {"gcc10": True, "gcc12": True, "gcc14": True},
            ["10.5.0", "12.4.0", "14.2.0"],
        ),
        # a version without the effect at an end only bounds the span
        ({"gcc10": False, "gcc12": True, "gcc14": True}, ["12.4.0", "14.2.0"]),
        ({"gcc10": True, "gcc12": True, "gcc14": False}, ["10.5.0", "12.4.0"]),
        # one inside it refutes the rule
        ({"gcc10": True, "gcc12": False, "gcc14": True}, None),
        # no version saw it
        ({"gcc10": False, "gcc12": False}, None),
        # another family's effect does not witness this one
        ({"clang19": True}, None),
    ],
)
def test_a_family_witness_spans_the_versions_that_saw_the_effect(
    tmp_path, changed, versions
):
    result = knowledge_export.export(
        [_family_rule()], _matrix_receipts(tmp_path, changed)
    )
    if versions is None:
        assert result.pack["rules"] == [] and result.dropped
        return
    (rule,) = result.pack["rules"]
    assert [w["version"] for w in rule["oracle"]["witnesses"]] == versions
    assert {w["family"] for w in rule["oracle"]["witnesses"]} == {"gcc"}


def _two_probe_receipts(tmp: Path, p: dict[str, bool], q: dict[str, bool]) -> Path:
    root = _matrix_receipts(tmp, p)
    path = root / "m" / "receipt.json"
    data = json.loads(path.read_text())
    data["observations"] += [
        {"toolchain": k, "probe": "q", "changed": v} for k, v in q.items()
    ]
    path.write_text(json.dumps(data))
    return root


@pytest.mark.parametrize(
    ("p", "q", "kept"),
    [
        # each probe's own span is clean and so is the rule's
        ({"gcc10": True, "gcc12": True}, {"gcc10": True, "gcc12": True}, True),
        # p bounds itself at gcc12, but q carries the rule's span to gcc14:
        # p's silence on gcc14 sits inside the rule's span and refutes it
        (
            {"gcc10": True, "gcc12": True, "gcc14": False},
            {"gcc10": True, "gcc14": True},
            False,
        ),
        # silence outside every probe's effect still only bounds the rule
        (
            {"gcc10": False, "gcc12": True},
            {"gcc10": False, "gcc12": True},
            True,
        ),
    ],
)
def test_refutation_is_judged_against_the_rule_span_across_probes(tmp_path, p, q, kept):
    raw = _family_rule()
    raw["oracle"]["witnesses"].append({"receipt": "m", "family": "gcc", "probe": "q"})
    result = knowledge_export.export([raw], _two_probe_receipts(tmp_path, p, q))
    assert bool(result.pack["rules"]) is kept
    assert bool(result.dropped) is not kept


def test_refutation_is_judged_against_the_span_across_receipts(tmp_path):
    """A witness from another receipt extends the claimed span over a
    version where this receipt's probe saw nothing: that refutes the rule."""
    root = _matrix_receipts(tmp_path, {"gcc10": True, "gcc12": False})
    (root / "n").mkdir()
    (root / "n" / "receipt.json").write_text(
        json.dumps(
            {
                "toolchains": {"gcc14": "gcc-14 (Ubuntu 14.2.0-4ubuntu2) 14.2.0"},
                "observations": [{"toolchain": "gcc14", "probe": "p", "changed": True}],
            }
        )
    )
    raw = _family_rule()
    alone = knowledge_export.export([raw], root)
    assert alone.pack["rules"], alone.dropped  # gcc12 only bounds gcc10's span
    raw["oracle"]["witnesses"].append({"receipt": "n", "family": "gcc", "probe": "p"})
    joined = knowledge_export.export([raw], root)
    assert joined.pack["rules"] == [] and "gcc12" in joined.dropped[0]


def test_discovery_resolves_a_relative_search_dir(tmp_path, monkeypatch):
    (tmp_path / "tools").mkdir()
    for name in ("gcc-12", "g++-12"):
        (tmp_path / "tools" / name).touch()
    monkeypatch.chdir(tmp_path)
    (found,) = knowledge_witness.matrix_compilers(["gcc"], [Path("tools")])
    assert Path(found.cc).is_absolute() and Path(found.cxx).is_absolute()
    assert Path(found.cc) == tmp_path / "tools" / "gcc-12"


@pytest.mark.parametrize(
    ("key", "banner", "version"),
    [
        ("clang19", "Ubuntu clang version 19.1.1 (1ubuntu1~24.04.2)", "19.1.1"),
        ("gcc13", "gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0", "13.3.0"),
        ("clang14", "Ubuntu clang version 14.0.6", "14.0.6"),
        ("gcc9", "gcc (GCC) 9.4.0", "9.4.0"),
    ],
)
def test_a_toolchain_version_is_the_one_its_key_names(tmp_path, key, banner, version):
    """A distribution suffix such as ``~24.04.2`` is not the compiler version."""
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "receipt.json").write_text(
        json.dumps({"toolchains": {key: banner}})
    )
    assert knowledge_export.resolve_toolchain(tmp_path, "r", key)[1] == version


def test_matrix_discovery_pairs_versioned_drivers(tmp_path):
    for name in (
        "gcc-12",
        "g++-12",
        "gcc-14",
        "clang-17",
        "clang++-17",
        "gcc-ar-12",
        "clang-format-17",
    ):
        (tmp_path / name).touch()
    found = knowledge_witness.matrix_compilers(["gcc", "clang"], [tmp_path])
    # gcc-14 has no g++-14; gcc-ar-12/clang-format-17 are not drivers.
    assert [(c.family, c.cc, c.cxx) for c in found] == [
        ("clang", str(tmp_path / "clang-17"), str(tmp_path / "clang++-17")),
        ("gcc", str(tmp_path / "gcc-12"), str(tmp_path / "g++-12")),
    ]


def test_a_campaign_runs_each_major_version_once(monkeypatch):
    keys = {"gcc": "gcc13", "gcc-13": "gcc13", "gcc-12": "gcc12"}
    monkeypatch.setattr(
        knowledge_witness, "toolchain_key", lambda c: (keys[c.cc], c.cc)
    )
    monkeypatch.setattr(
        knowledge_witness, "observe", lambda c, p: {"probe": p.id, "cc": c.cc}
    )
    compilers = [knowledge_witness.Compiler("gcc", cc, "g++") for cc in keys]
    receipt = knowledge_witness.campaign(compilers)
    assert sorted(receipt["toolchains"]) == ["gcc12", "gcc13"]
    assert {o["cc"] for o in receipt["observations"]} == {"gcc", "gcc-12"}


# --- the witness campaign itself, on real compilers ---------------------------------


def _installed_compilers() -> list:
    import os

    families = list(knowledge_witness.FAMILIES)
    return knowledge_witness.default_compilers(
        families
    ) + knowledge_witness.matrix_compilers(
        families, [Path(p) for p in os.get_exec_path()]
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", _installed_compilers(), ids=lambda c: c.cc)
def test_witness_probes_reproduce_the_committed_receipt(compiler):
    """Every installed compiler the committed receipt ran reproduces it, on
    the kind of host the receipt was taken on: an effect such as
    ``-mms-bitfields`` belongs to the target, so a Mach-O ``gcc-13`` is not
    the receipt's ``gcc13``."""
    import platform

    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    host = {"system": platform.system(), "machine": platform.machine()}
    if receipt["host"] != host:
        pytest.skip(f"receipt taken on {receipt['host']}, this host is {host}")
    key = knowledge_witness.toolchain_key(compiler)
    if key is None:
        pytest.skip(f"{compiler.cc} not installed")
    committed = {
        o["probe"]: o["changed"]
        for o in receipt["observations"]
        if o["toolchain"] == key[0]
    }
    if not committed:
        pytest.skip(f"receipt has no {key[0]} observations")
    for probe in knowledge_witness.PROBES:
        assert (
            knowledge_witness.observe(compiler, probe)["changed"] is committed[probe.id]
        ), probe.id


_GCC = knowledge_witness.Compiler("gcc", "gcc", "g++")


def _failing_measure(stderr: str):
    import subprocess

    def measure(compiler, probe, flags, work):
        if flags:
            raise subprocess.CalledProcessError(1, ["cc"], stderr=stderr)
        return 4

    return measure


@pytest.mark.parametrize(
    "stderr",
    [
        "clang++: error: unknown argument: '-fabi-version=2'",
        "gcc: error: unrecognized command-line option '-mfoo'",
        "cc1: error: unrecognized command line option '-mfoo'",
    ],
)
def test_witness_records_a_rejected_option_as_an_unchanged_error(monkeypatch, stderr):
    monkeypatch.setattr(knowledge_witness, "_measure", _failing_measure(stderr))
    probe = knowledge_witness.PROBES[0]
    row = knowledge_witness.observe(_GCC, probe)
    assert row["changed"] is False and row["error"] == [stderr]
    assert "with_flags" not in row


@pytest.mark.parametrize(
    "stderr",
    [
        "./probe: Segmentation fault",
        "nm: libprobe.so: file format not recognized",
        "",
    ],
)
def test_witness_raises_on_any_other_measurement_failure(monkeypatch, stderr):
    """A probe or nm failure is not an observation: it must stop the campaign
    instead of reading as a negative control."""
    import subprocess

    monkeypatch.setattr(knowledge_witness, "_measure", _failing_measure(stderr))
    with pytest.raises(subprocess.CalledProcessError):
        knowledge_witness.observe(_GCC, knowledge_witness.PROBES[0])
