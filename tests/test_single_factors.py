"""Keep executable witnesses and edition-specific production IDs in sync."""

import csv
import json
import platform
import runpy
import shutil
import subprocess
import sys

import pytest

from abiforge.model.aggregate_designators import N5054_HEAD as LATER_DESIGNATOR_HEAD
from abiforge.model.annotation_blocks import HEADS as ANNOTATION_BLOCK_HEADS
from abiforge.model.class_property_sequences import HEAD as CLASS_PROPERTY_SEQUENCE_HEAD
from abiforge.model.condition_declarations import HEAD as CONDITION_DECLARATION_HEAD
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.contract_assertions import HEADS as CONTRACT_ASSERTION_HEADS
from abiforge.model.deleted_function_bodies import HEADS as DELETED_BODY_HEADS
from abiforge.model.embed_resources import HEADS as EMBED_HEADS
from abiforge.model.expansion_statements import HEADS as EXPANSION_STATEMENT_HEADS
from abiforge.model.friend_type_lists import HEADS as FRIEND_TYPE_LIST_HEADS
from abiforge.model.module_line_directives import HEADS as MODULE_LINE_DIRECTIVE_HEADS
from abiforge.model.nofun_declarators import HEADS as NOFUN_HEADS
from abiforge.model.reflected_member_pointers import (
    HEADS as REFLECTED_MEMBER_POINTER_HEADS,
)
from abiforge.model.simple_template_names import HEAD as SIMPLE_TEMPLATE_NAME_HEAD
from abiforge.model.single_factors import (
    FUNDAMENTALS,
    HEADERS,
    OPTIONS,
    PARAMETERS,
    applies_in,
)
from abiforge.model.static_assert_messages import HEAD as STATIC_ASSERT_MESSAGE_HEAD
from abiforge.model.structured_bindings import HEADS as STRUCTURED_BINDING_HEADS
from abiforge.model.template_argument_names import HEAD as TEMPLATE_ARGUMENT_NAME_HEAD
from abiforge.model.type_template_defaults import HEADS as TYPE_TEMPLATE_DEFAULT_HEADS
from abiforge.model.variable_concept_template_defaults import (
    HEADS as VARIABLE_CONCEPT_TEMPLATE_HEADS,
)
from abiforge.run import single_factors
from abiforge.run.grammar_evidence import describe_evidence


def test_each_edit_has_a_unique_id_and_a_production_in_every_applicable_edition():
    edits = PARAMETERS + HEADERS
    assert len({e.name for e in edits}) == len(edits)
    assert set(FUNDAMENTALS) <= {e.name for e in PARAMETERS}
    with single_factors.MAP.open() as file:
        grammar = {r["production"]: r for r in csv.DictReader(file)}
    for edit in edits:
        assert edit.through is None or edit.since <= edit.through
    for std, draft in single_factors.DRAFT.items():
        for e in edits:
            if applies_in(e, STANDARD_BY_NAME[std].year):
                assert grammar[e.grammar][draft] == "1", (e.name, draft)


def test_minimum_n3337_selection_covers_each_annex_head_once():
    script = single_factors.MAP.with_name("minimum_witnesses.py")
    output = subprocess.check_output([sys.executable, str(script)], text=True)
    rows = list(csv.DictReader(output.splitlines()))
    with single_factors.MAP.open() as source:
        expected = {
            r["production"] for r in csv.DictReader(source) if r["n3337"] == "1"
        }
    assert {r["production"] for r in rows} == expected
    selected = {r["representative_edit"] for r in rows}
    assert len(rows) == len(selected) == len(expected) == 265
    registered = {e.name: e for e in PARAMETERS + HEADERS if applies_in(e, 2011)}
    for row in rows:
        assert registered[row["representative_edit"]].grammar == row["production"]


def test_inventory_counts_registered_grammar_in_each_edition():
    inventory = single_factors.grammar_inventory()
    assert inventory["c++11"]["missing"] == []
    assert inventory["c++14"]["registered"] == inventory["c++14"]["heads"] == 269
    assert inventory["c++14"]["missing"] == []
    assert inventory["c++17"]["registered"] == inventory["c++17"]["heads"] == 274
    assert inventory["c++17"]["missing"] == []
    cxx26 = inventory["c++26"]
    assert (cxx26["draft"], cxx26["heads"], cxx26["registered"]) == ("n5050", 400, 400)
    cxx26_heads = {
        row["production"]
        for row in csv.DictReader(single_factors.MAP.read_text().splitlines())
        if row["n5050"] == "1"
    }
    assert {
        *EMBED_HEADS,
        *MODULE_LINE_DIRECTIVE_HEADS,
        *DELETED_BODY_HEADS,
        STATIC_ASSERT_MESSAGE_HEAD,
        CLASS_PROPERTY_SEQUENCE_HEAD,
        CONDITION_DECLARATION_HEAD,
        *STRUCTURED_BINDING_HEADS,
        *FRIEND_TYPE_LIST_HEADS,
        TEMPLATE_ARGUMENT_NAME_HEAD,
        *TYPE_TEMPLATE_DEFAULT_HEADS,
        *VARIABLE_CONCEPT_TEMPLATE_HEADS,
        *REFLECTED_MEMBER_POINTER_HEADS,
        *CONTRACT_ASSERTION_HEADS,
        *EXPANSION_STATEMENT_HEADS,
        *ANNOTATION_BLOCK_HEADS,
    } <= cxx26_heads - set(cxx26["missing"])
    assert cxx26["missing"] == []
    assert inventory["c++20"]["registered"] == inventory["c++20"]["heads"] == 332
    assert inventory["c++20"]["missing"] == []
    assert "elaborated-enum-specifier" not in inventory["c++20"]["missing"]
    assert inventory["c++23"]["registered"] == inventory["c++23"]["heads"] == 351
    assert inventory["c++23"]["missing"] == []
    assert {"name-declaration", "special-declaration"}.isdisjoint(cxx26["missing"])
    assert all(
        {
            "basic-s-char",
            "conditional-escape-sequence",
            "conditional-escape-sequence-char",
        }.isdisjoint(inventory[edition]["missing"])
        for edition in ("c++23", "c++26")
    )
    assert all(
        {"identifier-start", "identifier-continue"}.isdisjoint(
            inventory[edition]["missing"]
        )
        for edition in ("c++23", "c++26")
    )
    assert all(
        not {
            "preprocessing-operator",
            "export-declaration",
            "module-name",
            "module-name-qualifier",
            "module-import-declaration",
            "module-partition",
            "global-module-fragment",
            "pp-global-module-fragment",
            "private-module-fragment",
            "module-declaration",
            "pp-module",
            "pp-import",
            "module-file",
            "pp-private-module-fragment",
            "keyword",
        }
        & set(inventory[edition]["missing"])
        for edition in ("c++20", "c++23", "c++26")
    )
    assert all(
        not {"size-suffix", "label", "label-seq"} & set(inventory[edition]["missing"])
        for edition in ("c++23", "c++26")
    )
    assert "c-char" not in inventory["c++20"]["missing"]
    assert all(
        not {
            "c-char",
            "basic-c-char",
            "numeric-escape-sequence",
            "simple-escape-sequence-char",
            "simple-hexadecimal-digit-sequence",
            "simple-octal-digit-sequence",
        }
        & set(inventory[std]["missing"])
        for std in ("c++23", "c++26")
    )
    assert all(
        not {"d-char", "r-char", "s-char"} & set(inventory[std]["missing"])
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        "asm-declaration" not in inventory[std]["missing"]
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        not {
            "user-defined-floating-point-literal",
            "floating-point-literal",
            "floating-point-suffix",
        }
        & set(inventory[std]["missing"])
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        not {"n-char", "n-char-sequence", "named-universal-character"}
        & set(inventory[std]["missing"])
        for std in ("c++23", "c++26")
    )
    assert all(
        not {"compare-expression", "operator", "operator-or-punctuator"}
        & set(inventory[std]["missing"])
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        not {"designator", "designated-initializer-list"}
        & set(inventory[std]["missing"])
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        "explicit-specifier" not in inventory[std]["missing"]
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        "conditionally-supported-directive" not in inventory[std]["missing"]
        for std in ("c++17", "c++20", "c++23", "c++26")
    )
    assert all(
        "using-enum-declaration" not in inventory[std]["missing"]
        for std in ("c++20", "c++23", "c++26")
    )
    assert all(
        "using-enum-declarator" not in inventory[std]["missing"]
        for std in ("c++23", "c++26")
    )
    assert {
        "pack-index-specifier",
        "pack-index-expression",
        *ANNOTATION_BLOCK_HEADS,
    } <= (cxx26_heads - set(cxx26["missing"]))
    assert {
        "pack-index-template-name",
        LATER_DESIGNATOR_HEAD,
        SIMPLE_TEMPLATE_NAME_HEAD,
        *NOFUN_HEADS,
    }.isdisjoint(cxx26_heads)


def test_cxx26_grammar_import_requires_its_document_number(tmp_path):
    importer = runpy.run_path(str(single_factors.MAP.with_name("import_grammar.py")))
    source = importer["draft_source_productions"]
    config = tmp_path / "config.tex"
    config.write_text(
        r"\newcommand{\docno}{N5054}"
        "\n"
        r"\newcommand{\prevdocno}{N5050}",
        encoding="utf-8",
    )
    (tmp_path / "std.tex").write_text(r"\include{grammar}", encoding="utf-8")
    (tmp_path / "grammar.tex").write_text(
        r"\begin{ncbnf}\nontermdef{translation-unit}\end{ncbnf}", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="expected the n5050 source"):
        source(tmp_path)

    config.write_text(r"\newcommand{\docno}{N5050}", encoding="utf-8")
    assert source(tmp_path) == {"translation-unit"}


def test_inventory_emits_edition_specific_receipts_and_scoped_proofs(
    tmp_path, monkeypatch
):
    output = tmp_path / "inventory.json"
    monkeypatch.setattr(sys, "argv", ["single_factors", str(output), "--inventory"])
    single_factors.main()
    inventory = json.loads(output.read_text(encoding="utf-8"))

    for edition in inventory.values():
        registered = set(edition["registered_heads"])
        verified = set(edition["verified_heads"])
        reduced = set(edition["reduced_heads"])
        certified = set(edition["certified_heads"])
        heads = registered | set(edition["missing"])
        assert reduced <= certified <= verified <= registered
        assert len(registered) == edition["registered"]
        assert len(verified) == edition["verified"]
        assert len(reduced) == edition["reduced"]
        assert edition["open"]["registration"] == edition["missing"]
        assert set(edition["open"]["verification"]) == heads - verified
        assert set(edition["open"]["without_schedule_certificate"]) == heads - certified

    assert "annotation" not in inventory["c++23"]["evidence"]
    for edition in ("c++11", "c++14", "c++17", "c++20", "c++23", "c++26"):
        assert inventory[edition]["open"]["verification"] == []
    annotation = inventory["c++26"]["evidence"]["annotation"]
    assert len(annotation) == 1
    assert annotation[0]["arguments"] == ["--annotations"]
    assert {p["minimum"] for p in annotation[0]["certificates"]} == {9, 16}
    assert all(p["reference"] == 256 for p in annotation[0]["certificates"])
    assert all(".lean#L" in p["proof"] for p in annotation[0]["certificates"])
    sources = inventory["c++11"]["evidence"]["simple-type-specifier"]
    client_receipts = [
        entry for entry in sources if "paired-client-results.csv#L" in entry["source"]
    ]
    assert client_receipts
    assert all(not entry.get("certificates") for entry in client_receipts)
    signedness = [
        entry
        for entry in sources
        if entry["source"] == "abiforge/run/callable_signedness.py"
    ]
    assert {entry["arguments"][-1] for entry in signedness} == {"clang", "castxml"}
    assert all(
        {(proof["minimum"], proof["reference"]) for proof in entry["certificates"]}
        == {(4, 144), (16, 144), (288, 3456)}
        for entry in signedness
    )
    assert "simple-type-specifier" in inventory["c++11"]["reduced_heads"]
    indexed_slots = [
        entry
        for entry in inventory["c++26"]["evidence"]["pack-index-specifier"]
        if entry["source"] == "abiforge/run/callable_pack_index_slots.py"
    ]
    assert {entry["arguments"][-1] for entry in indexed_slots} == {"castxml", "clang"}
    assert all(
        {(proof["minimum"], proof["reference"]) for proof in entry["certificates"]}
        == {(16, 256)}
        for entry in indexed_slots
    )
    pack_proofs = [
        entry
        for entry in inventory["c++26"]["evidence"]["pack-index-specifier"]
        if entry["source"]
        in {"abiforge/run/pack_index_callable.py", "abiforge/run/pack_index_returns.py"}
    ]
    assert len(pack_proofs) == 11
    assert {(entry["source"], tuple(entry["arguments"])) for entry in pack_proofs} == {
        ("abiforge/run/pack_index_callable.py", ()),
        ("abiforge/run/pack_index_returns.py", ()),
        ("abiforge/run/pack_index_returns.py", ("--callbacks",)),
        ("abiforge/run/pack_index_returns.py", ("--selected-callbacks",)),
        ("abiforge/run/pack_index_returns.py", ("--wrapped-callbacks",)),
        ("abiforge/run/pack_index_returns.py", ("--cv-callbacks",)),
        ("abiforge/run/pack_index_returns.py", ("--template-owners",)),
        ("abiforge/run/pack_index_returns.py", ("--alias-chains",)),
        ("abiforge/run/pack_index_returns.py", ("--decorated-aliases",)),
        ("abiforge/run/pack_index_returns.py", ("--stacked-aliases",)),
        ("abiforge/run/pack_index_returns.py", ("--reference-aliases",)),
    }
    for entry in pack_proofs:
        [proof] = entry["certificates"]
        assert (proof["reference"], proof["minimum"]) == (64, 16)
    pack_return_replays = [
        entry
        for entry in inventory["c++26"]["evidence"]["pack-index-specifier"]
        if entry["source"]
        in {
            "abiforge/run/pack_index_array_returns.py",
            "abiforge/run/pack_index_method_replacements.py",
            "abiforge/run/pack_index_overload_returns.py",
        }
    ]
    assert len(pack_return_replays) == 8
    assert {
        (entry["source"], tuple(entry["arguments"])) for entry in pack_return_replays
    } == {
        ("abiforge/run/pack_index_array_returns.py", ()),
        ("abiforge/run/pack_index_method_replacements.py", ()),
        ("abiforge/run/pack_index_overload_returns.py", ()),
        ("abiforge/run/pack_index_overload_returns.py", ("--members",)),
        ("abiforge/run/pack_index_overload_returns.py", ("--relative",)),
        ("abiforge/run/pack_index_overload_returns.py", ("--members", "--relative")),
        ("abiforge/run/pack_index_overload_returns.py", ("--namespace-lookup",)),
        ("abiforge/run/pack_index_overload_returns.py", ("--base-using",)),
    }
    for entry in pack_return_replays:
        [proof] = entry["certificates"]
        assert proof["theorem"] == "minimum_rows"
        assert (proof["reference"], proof["minimum"]) == (64, 16)


def test_inventory_distinguishes_full_schedule_from_missing_certificate():
    head = "type-id"
    summary = describe_evidence(
        "c++26",
        {head},
        {head},
        {head: [{"certificates": [{"minimum": 4, "reference": 4}]}]},
    )
    assert summary["verified_heads"] == [head]
    assert summary["certified_heads"] == [head]
    assert summary["reduced_heads"] == []
    assert summary["open"]["without_schedule_certificate"] == []


@pytest.mark.integration
def test_single_factor_cpp20_receipt(tmp_path, monkeypatch):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("Linux x86-64 witnesses")
    if not all(shutil.which(tool) for tool in ("g++", "castxml")):
        pytest.skip("requires GCC and CastXML")
    output = tmp_path / "receipt.json"
    monkeypatch.setattr(sys, "argv", ["single_factors", str(output)])
    single_factors.main()
    receipt = json.loads(output.read_text())
    assert {e.name for e in PARAMETERS if applies_in(e, 2020)} == {
        r["name"] for r in receipt["parameters"]
    }
    assert {e.name for e in HEADERS if applies_in(e, 2020)} == {
        r["name"] for r in receipt["header_edits"]
    }
    assert {None, *OPTIONS} <= {r["flag"] for r in receipt["option_trials"]}
    assert receipt["reduction"]["mode"] == "reduced"
    assert receipt["reduction"]["skipped"] >= 2
    assert all(
        r["checker"]["verdict"] == "BREAKING" and r["attributed_break"]
        for r in receipt["parameters"]
        if not r["frozen_object_links"]
    )
    controls = [r for r in receipt["parameters"] if r["frozen_object_links"]]
    assert len(controls) == 4
    assert all(
        r["checker"]["verdict"] == "NO_CHANGE" and not r["attributed_break"]
        for r in controls
    )
    contexts = {r["name"]: r["old_client_compiles"] for r in receipt["header_edits"]}
    assert contexts["constexpr-runtime-client"]
    assert not any(
        contexts[name]
        for name in (
            "constexpr-function",
            "constexpr-template-argument",
            "constexpr-case-label",
            "constexpr-enum-initializer",
        )
    )
    assert receipt["option_trials"][0]["checker"]["verdict"] == "NO_CHANGE"
    representatives = {}
    for row in receipt["option_trials"]:
        if "unavailable" in row:
            continue
        digest = row["replay_sha256"]
        assert row["client_executed"] == (digest not in representatives)
        representative = representatives.setdefault(digest, row)
        assert row["representative_flag"] == representative["flag"]
        assert row["observed"] == representative["observed"]
        assert "checker" in row


def test_scoped_reduction_reference_and_fail_closed():
    from abiforge.model.single_factor_reduction import (
        RENAME,
        header_candidates,
        option_decisions,
        reduction_receipt,
    )

    assert not option_decisions("15.0.0")
    rules = option_decisions("14.2.0")
    flags = {rule.factor for rule in rules}
    assert not flags.intersection({"-O0", "-O2", "-Werror", "-g", "-DMODE=1"})
    headers = [
        {"name": name, "old_client_compiles": True}
        for name in (RENAME, *(e.name for e in header_candidates()))
    ]
    trials = [
        {"flag": flag, "observed": [1], "changed_indices": []}
        for flag in (None, *flags, "-O2")
    ]
    report = reduction_receipt(rules, headers, trials, reduced=False)
    assert report["skipped"] == 0
    assert report["option_layout_status"]["-O2"] == "no_effect_observed"
    trials[1]["observed"] = [2]
    with pytest.raises(ValueError, match="representative disagrees"):
        reduction_receipt(rules, headers, trials, reduced=False)
    with pytest.raises(ValueError, match="missing representative"):
        reduction_receipt(rules, headers, trials[1:], reduced=True)


@pytest.mark.integration
def test_optimization_is_observable_through_a_public_header(tmp_path):
    import subprocess

    from abiforge.model.single_factor_reduction import option_decisions

    if (
        not all(shutil.which(tool) for tool in ("g++", "nm"))
        or platform.system() != "Linux"
    ):
        pytest.skip("requires GNU C++ and nm on Linux")
    flags = ("-O0", "-O2")
    reduced = {r.factor for r in option_decisions("14.2.0")}
    assert not reduced.intersection(flags)
    src = "#ifdef __OPTIMIZE__\nvoid api(long) {}\n#else\nvoid api(int) {}\n#endif\n"
    for flag, name in zip(flags, ("api(int)", "api(long)"), strict=True):
        obj = tmp_path / "api.o"
        subprocess.run(
            ["g++", flag, "-x", "c++", "-c", "-o", obj, "-"],
            input=src,
            text=True,
            check=True,
        )
        assert name in subprocess.check_output(
            ["nm", "-C", "--defined-only", obj], text=True
        )


@pytest.mark.integration
def test_replay_key_ignores_only_build_id_bytes(tmp_path):
    import subprocess

    if platform.system() != "Linux" or not shutil.which("g++"):
        pytest.skip("requires GNU C++ and ELF linker")
    library = tmp_path / "libprobe.so"

    def key(build_id, value):
        subprocess.run(
            [
                "g++",
                "-x",
                "c++",
                "-shared",
                "-fPIC",
                "-s",
                f"-Wl,--build-id=0x{build_id}",
                "-o",
                library,
                "-",
            ],
            text=True,
            check=True,
            input=f'extern "C" int observed() {{return {value};}}',
        )
        return single_factors.replay_key(library)

    original = key("12345678", 1)
    other_id = key("23456789", 1)
    assert original[0] != other_id[0]
    assert original[1] == other_id[1]
    assert original[1] != key("12345678", 2)[1]
