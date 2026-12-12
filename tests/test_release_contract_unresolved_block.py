"""Unit coverage for the release report's ``contract_unresolved`` block.

The integration test (`test_release_contract_unresolved_source.py`) proves
the CLI end to end; these pin the projection itself: the value and the
ADR-049 provenance a member carries, and the summary lifting it.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from abicheck.compatibility_evaluation_config import ValueProvenance
from abicheck.compatibility_evaluation_frontend import CONTRACT_UNRESOLVED_FIELD
from abicheck.contract_relevance_types import SelectorLayer
from abicheck.frontends.cli.release_report import render_release_summary
from abicheck.workflows.member_compare import contract_unresolved_block


def _result(value: str, prov: ValueProvenance | None) -> SimpleNamespace:
    provenance = {} if prov is None else {CONTRACT_UNRESOLVED_FIELD: prov}
    provenance["scope.public"] = ValueProvenance(layer=SelectorLayer.BUILT_IN_DEFAULT)
    config = SimpleNamespace(
        contract=SimpleNamespace(unresolved=value), provenance=provenance
    )
    return SimpleNamespace(evaluation_config=config)


def test_block_names_the_config_file_that_set_warn() -> None:
    prov = ValueProvenance(
        layer=SelectorLayer.PROJECT_CONFIG, path="/p/.abicheck.yml", sha256="ab" * 32
    )
    assert contract_unresolved_block(_result("warn", prov)) == {
        "value": "warn",
        "source": {
            "layer": "project_config",
            "path": "/p/.abicheck.yml",
            "sha256": "ab" * 32,
        },
    }


def test_block_names_a_pack_manifest() -> None:
    prov = ValueProvenance(
        layer=SelectorLayer.EXPLICIT_CLI, source_kind="pack_manifest", reference="svs"
    )
    block = contract_unresolved_block(_result("warn", prov))
    assert block is not None
    assert block["source"] == {
        "layer": "explicit_cli",
        "source_kind": "pack_manifest",
        "reference": "svs",
    }


def test_no_block_without_a_resolved_config_or_field() -> None:
    assert contract_unresolved_block(SimpleNamespace()) is None
    assert contract_unresolved_block(SimpleNamespace(evaluation_config=None)) is None
    empty = SimpleNamespace(evaluation_config=SimpleNamespace(provenance={}))
    assert contract_unresolved_block(empty) is None
    # A config whose provenance lacks the field: nothing is invented.
    assert contract_unresolved_block(_result("warn", None)) is None


def _render(libs: list[dict]) -> dict:
    out = render_release_summary(
        "json",
        "NO_CHANGE",
        Path("/o"),
        Path("/n"),
        libs,
        [],
        [],
        {},
        {},
        [],
        bundle_result=None,
        matrix_result=None,
        contract_coverage_exit_contribution=0,
        contract_coverage_failure_count=1,
    )
    return json.loads(out)


def test_summary_lifts_the_member_block_and_omits_it_when_absent() -> None:
    block = {"value": "warn", "source": {"layer": "project_config"}}
    data = _render(
        [
            {
                "library": "a.so",
                "verdict": "NO_CHANGE",
                # The block rides the contract-coverage axis: it is stamped only when
                # contract evaluation ran for the member.
                "contract_coverage_exit_contribution": 0,
                "contract_unresolved": block,
            },
            {"library": "b.so", "verdict": "NO_CHANGE"},
        ]
    )
    assert data["contract_unresolved"] == block
    assert "contract_unresolved" not in _render(
        [{"library": "a.so", "verdict": "NO_CHANGE"}]
    )
