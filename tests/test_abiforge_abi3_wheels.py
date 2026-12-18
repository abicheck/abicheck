# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

import _yaml_fast
import pytest

from abiforge.checkers.tools import Step
from abiforge.run import abi3_wheels


@pytest.mark.parametrize(
    ("error", "matched"),
    [
        ("/wheel/_core.abi3.so: undefined symbol: PyType_GetName", True),
        (
            "Error relocating /wheel/_core.abi3.so: PyType_GetName: symbol not found",
            True,
        ),
        ("/wheel/_core.abi3.so: undefined symbol: PyType_GetNameExtra", False),
        (
            "Error relocating /wheel/_core.abi3.so: ExtraPyType_GetName: symbol not found",
            False,
        ),
        ("No module named 'abi3_second._core'", False),
    ],
    ids=["glibc", "musl", "glibc-symbol-prefix", "musl-symbol-suffix", "unrelated"],
)
@pytest.mark.parametrize("audit_state", ["complete", "missing-member", "wrong-member"])
def test_import_oracle_requires_exact_missing_symbol(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: str,
    matched: bool,
    audit_state: str,
) -> None:
    wheel = tmp_path / "fixture-cp39-abi3-linux_x86_64.whl"
    with ZipFile(wheel, "w"):
        pass
    monkeypatch.setattr(abi3_wheels, "_build", lambda *args: wheel)

    def import_probe(argv: list[str], log: Path) -> Step:
        log.write_text(json.dumps({"first": 7, "second_import_error": error}))
        return Step(argv, 0, 0)

    def audit(wheel: Path, report: Path, *, floor: str | None) -> Step:
        first = "abi3_first/_core.abi3.so"
        second = "abi3_second/_core.abi3.so"
        members = [first] if audit_state == "missing-member" else [first, second]
        report.write_text(
            json.dumps(
                {
                    "comparison_scope": {"completeness": "complete"},
                    "members": [{"member": name} for name in members],
                    "findings": [
                        {
                            "kind": "python_stable_abi_violation",
                            "member": first
                            if audit_state == "wrong-member"
                            else second,
                            "observed_value": ["PyType_GetName (added 3.11)"],
                        }
                    ],
                }
            )
        )
        return Step([], 0, 0)

    monkeypatch.setattr(abi3_wheels, "run_tool", import_probe)
    monkeypatch.setattr(abi3_wheels, "audit_wheel", audit)
    case = next(case for case in abi3_wheels.CASES if case.name == "symbol-above-floor")
    result = abi3_wheels._audit_case(
        tmp_path / "case", case, Path("python3.12"), Path("python3.9"), ".so"
    )
    expected = {
        "complete": ("pass", "pass"),
        "missing-member": ("inconclusive", "unknown"),
        "wrong-member": ("fail", "fail"),
    }
    check, combined = expected[audit_state]
    assert result["status"] == (
        "passed" if matched and audit_state == "complete" else "mismatch"
    )
    assessment = result["compatibility_check"]
    assert assessment["checker"]["status"] == check
    assert assessment["status"] == (combined if matched else "oracle-conflict")


def test_ci_uploads_campaign_diagnostics_after_success_or_failure() -> None:
    workflow = (
        Path(__file__).resolve().parents[1] / ".github/workflows/abiforge-matrices.yml"
    )
    jobs = _yaml_fast.safe_load(workflow.read_text())["jobs"]
    steps = jobs["abi3-wheels"]["steps"]
    run_index, run = next(
        (index, step["run"])
        for index, step in enumerate(steps)
        if "python -m abiforge.run.abi3_wheels" in step.get("run", "")
    )
    uploads = [
        step
        for step in steps[run_index + 1 :]
        if step.get("uses", "").startswith("actions/upload-artifact@")
    ]
    assert len(uploads) == 1
    upload = uploads[0]
    assert upload["if"] == "always()"
    path = upload["with"]["path"].replace("${{ runner.temp }}", "$RUNNER_TEMP")
    assert f'"{path}"' in run


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="abi3 wheel campaign uses ELF")
def test_wheel_findings_match_the_cpython_import_oracle(tmp_path: Path) -> None:
    build = os.getenv("ABIFORGE_ABI3_BUILD_PYTHON")
    floor = os.getenv("ABIFORGE_ABI3_FLOOR_PYTHON")
    if not (build and floor):
        pytest.skip("provide the campaign's CPython 3.12 and 3.9 executables")

    root = tmp_path / "campaign"
    results = abi3_wheels.run_campaign(root, Path(build), Path(floor))
    assert [(row["case"], row["status"]) for row in results] == [
        ("compatible", "passed"),
        ("symbol-above-floor", "passed"),
        ("symbol-outside-stable-abi", "passed"),
    ]
    assert results[0]["findings"] == []
    assert results[1]["findings"] == [
        ("abi3_second/_core.abi3.so", "PyType_GetName (added 3.11)")
    ]
    assert [
        symbol for _, symbol in results[2]["findings"] if symbol != "cpython-312"
    ] == ["PyUnicode_AsUTF8"]
    assert len(list(root.glob("*/wheels/*.whl"))) == 3
    assert (root / "summary.json").is_file()
