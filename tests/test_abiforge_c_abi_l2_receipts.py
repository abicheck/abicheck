# SPDX-License-Identifier: Apache-2.0
"""Prove the C ABI L2 manifest depends on the underlying comparison evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from abiforge.run import c_abi_l2_receipts
from abiforge.run.c_abi_l2 import case_expectation
from abiforge.run.c_abi_l2_receipts import FAMILIES, comparison_reports


@pytest.mark.parametrize(
    "failure",
    [
        "",
        "legacy-live",
        "no-witness",
        "missing-live",
        "unequal-live",
        "wrong-operand",
        "wrong-frontend",
        "wrong-exit",
        "wrong-standard",
    ],
)
def test_case_reports_require_the_live_artifact_and_witness(
    tmp_path: Path, failure: str
) -> None:
    family = "scalar_return"
    cases = {f"{family}/old": {"language_standard": "c11", "client_exit": 17}}
    report_paths = []
    for variant in ("control", "break"):
        verdict, findings = case_expectation(family, variant)
        cases[f"{family}/{variant}"] = {
            "language_standard": "c11",
            "client_exit": 17 if variant == "control" else 29,
            "verdict": verdict,
            "findings": list(findings),
        }
        report = {
            "verdict": verdict,
            "exit": {"code": 4 if verdict == "BREAKING" else 0},
            "changes": [{"kind": kind, "symbol": symbol} for kind, symbol in findings],
            "layer_coverage": [
                {"layer": "L0", "status": "present"},
                {"layer": "L1", "status": "not_collected"},
                {"layer": "L2", "status": "present"},
            ],
        }
        folder = tmp_path / family / variant
        folder.mkdir(parents=True)
        for name in ("report.json", "report-live.json"):
            path = folder / name
            operand = {
                "frontend": "clang",
                "from_headers": True,
                "standard": "c11",
                "toolchain": {
                    "resolved_lang_mode": "c",
                    "target_pointer_width": "64",
                    "target_endianness": "little",
                    "target_triple_effective": "x86_64-pc-linux-gnu",
                },
            }
            if name == "report.json":
                operand["dump"] = {"frontend": "clang"}
            else:
                # A native frontend can record toolchain data during a live
                # read. It does not make that operand a stored dump.
                operand["dump"] = {"ast_toolchain": {"producer": "clang"}}
            path.write_text(
                json.dumps(
                    {
                        **report,
                        "input_provenance": {
                            side: {
                                **operand,
                                "revision_label": "unknown"
                                if name == "report.json"
                                else side,
                            }
                            for side in ("old", "new")
                        },
                    }
                )
            )
            report_paths.append(path)
    if failure == "no-witness":
        del cases[f"{family}/old"]["client_exit"]
    if failure == "missing-live":
        report_paths[-1].unlink()
        with pytest.raises(FileNotFoundError, match="report-live.json"):
            comparison_reports(tmp_path, tmp_path, family, cases, frontend="clang")
        return
    if failure == "unequal-live":
        changed = json.loads(report_paths[-1].read_text())
        changed["layer_coverage"][1]["status"] = "present"
        report_paths[-1].write_text(json.dumps(changed))
    if failure in {"wrong-operand", "wrong-frontend", "wrong-exit", "wrong-standard"}:
        changed = json.loads(report_paths[-1].read_text())
        if failure == "wrong-operand":
            changed["input_provenance"]["old"]["dump"] = {"frontend": "clang"}
        elif failure == "wrong-frontend":
            changed["input_provenance"]["old"]["frontend"] = "castxml"
        elif failure == "wrong-standard":
            changed["input_provenance"]["old"]["standard"] = "c2x"
        else:
            changed["exit"]["code"] = 0
        report_paths[-1].write_text(json.dumps(changed))
    if failure == "legacy-live":
        old = json.loads(report_paths[-1].read_text())
        del old["layer_coverage"]
        old.update(
            old_evidence_depth="headers",
            new_evidence_depth="headers",
            evidence_tiers=["elf", "header"],
        )
        report_paths[-1].write_text(json.dumps(old))
    elif failure:
        with pytest.raises(ValueError):
            comparison_reports(tmp_path, tmp_path, family, cases, frontend="clang")
        return
    assert comparison_reports(tmp_path, tmp_path, family, cases, frontend="clang") == [
        {
            "report": path.relative_to(tmp_path).as_posix(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for path in report_paths
    ]


@pytest.mark.parametrize(
    "failure", ["client", "source", "live", "stored", "gate", "finding", "pointer"]
)
def test_signature_verdict_requires_both_axes_and_reports(
    tmp_path: Path, failure: str
) -> None:
    from abiforge.run.c_abi_l2_policy import verify_preserved

    symbols = ("word_arg", "word_result", "new_result", "drop_last", "drop_sse")
    axes = [
        {
            "symbol": name,
            "abi": "sysv_amd64",
            "status": "preserved",
            "disagreement": None,
            "existing_verdict": "API_BREAK",
        }
        for name in symbols
    ]
    witness: dict[str, object] = {"client_exit": 17, "source_assignments": "rejected"}
    changes = [
        {
            "kind": kind,
            "symbol": symbol,
            "severity": "api_break",
            "gate_contribution": 2,
        }
        for kind, symbol in case_expectation("preserved_signature_edits", "break")[1]
    ]
    report = {
        "call_axis_shadow": axes,
        "verdict": "API_BREAK",
        "changes": changes,
        "exit": {"code": 2, "compatibility_contribution": 2},
    }
    live = tmp_path / "report-live.json"
    stored = tmp_path / "report.json"
    for path in (live, stored):
        path.write_text(json.dumps(report))
    assert verify_preserved(tmp_path, witness) == dict.fromkeys(symbols, "API_BREAK")
    if failure == "client":
        witness["client_exit"] = 97
    elif failure == "source":
        witness["source_assignments"] = "accepted"
    elif failure == "gate":
        stored.write_text(json.dumps({**report, "exit": {"code": 4}}))
    elif failure == "finding":
        changes[0]["gate_contribution"] = 4
        live.write_text(json.dumps(report))
    elif failure == "pointer":
        changes[:] = [
            row for row in changes if row["kind"] != "param_pointer_level_changed"
        ]
        stored.write_text(json.dumps(report))
    else:
        axes[-1]["status"] = "unknown"
        (live if failure == "live" else stored).write_text(json.dumps(report))
    with pytest.raises(ValueError):
        verify_preserved(tmp_path, witness)


def _write_receipts(root: Path, pairs: list[tuple[str, str]]) -> None:
    for frontend, family in pairs:
        folder = root / frontend / family
        folder.mkdir(parents=True)
        (folder / "receipt.json").write_text(
            json.dumps(
                {
                    "frontend": frontend,
                    "target": "linux-x86_64",
                    "abi": "sysv-amd64-lp64",
                    "libc": "glibc 2.39",
                    "inventory": {"tested_families": [family]},
                    "cases": {
                        f"{family}/{variant}": {"verdict": "COMPATIBLE"}
                        for variant in ("old", *FAMILIES[family])
                    },
                }
            )
        )


def test_a_sparse_summary_needs_every_family_but_not_every_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(c_abi_l2_receipts, "comparison_reports", lambda *a, **k: [])
    summarize = c_abi_l2_receipts.summarize_receipts
    pairs = [
        (frontend, family)
        for frontend in ("clang", "castxml", "gcc")
        for family in c_abi_l2_receipts.frontend_families(frontend)
    ]
    one_each = list({family: (fe, family) for fe, family in pairs}.values())
    assert len(one_each) < len(pairs)

    _write_receipts(tmp_path / "sparse", one_each)
    with pytest.raises(ValueError, match="missing C ABI receipts"):
        summarize(tmp_path / "sparse")
    summary = summarize(tmp_path / "sparse", sparse=True)
    assert summary["implemented_matrix_complete"] is False
    assert summary["target_profile_complete"] is False

    _write_receipts(tmp_path / "full", pairs)
    for sparse in (False, True):
        assert summarize(tmp_path / "full", sparse=sparse)[
            "implemented_matrix_complete"
        ]

    # A family no frontend checked blocks a sparse run too.
    _write_receipts(tmp_path / "gap", one_each[1:])
    with pytest.raises(ValueError, match=one_each[0][1]):
        summarize(tmp_path / "gap", sparse=True)
