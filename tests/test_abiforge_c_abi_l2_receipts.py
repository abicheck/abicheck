# SPDX-License-Identifier: Apache-2.0
"""Prove the C ABI L2 manifest depends on the underlying comparison evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from abiforge.run.c_abi_l2 import case_expectation
from abiforge.run.c_abi_l2_receipts import comparison_reports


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
