# SPDX-License-Identifier: Apache-2.0
"""Check the typed-path export and the join with native and SYCL evidence."""

from __future__ import annotations

import json
import platform
import shutil
from pathlib import Path

import pytest

from abiforge.run import compatibility_audit, recursive_layout, selection_certificate

HEADER = b"alignment,count,index,size,align,offset,extent\n"


@pytest.mark.parametrize(
    "row",
    [
        b"",
        b"8,2,2,48,8,16,4",
        b"8,2,0,48,8,46,4",
        b"3,2,0,48,8,16,4",
        b"8,2,0,48,8,16,4\n8,2,0,48,8,24,4",
    ],
)
def test_invalid_layout_export(row: bytes) -> None:
    with pytest.raises(ValueError):
        recursive_layout.cases(HEADER + row)


def test_lean_layout_boundary_controls() -> None:
    rows = recursive_layout.cases(recursive_layout.FIXTURE.read_bytes())
    assert {row[:3] for row in rows} == {
        (4, 1, 0),
        (4, 3, 2),
        (8, 3, 0),
        (8, 3, 1),
        (8, 3, 2),
        (16, 3, 2),
        (32, 4097, 4096),
    }
    assert max(row[5] for row in rows) > 65535


@pytest.mark.integration
@pytest.mark.parametrize(
    ("cc", "std"),
    [("gcc", "c17"), ("g++", "c++17"), ("clang", "c17"), ("clang++", "c++17")],
)
def test_recursive_layout_matches_compiler(cc: str, std: str, tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != (
        "Linux",
        "x86_64",
    ) or not shutil.which(cc):
        pytest.skip("requires a native x86-64 Linux compiler")
    comparisons = recursive_layout.measure(cc, std)["comparisons"]
    assert len(comparisons) == 7
    assert all(r["matches"] for r in comparisons)
    # Keep declaration inputs fixed and supply a plausible but false prediction.
    challenge = tmp_path / "wrong.csv"
    challenge.write_bytes(HEADER + b"8,3,1,64,8,24,4\n")
    wrong = recursive_layout.measure(cc, std, challenge)["comparisons"][0]
    assert wrong["measured"]["offset"] == 32
    assert not wrong["matches"]


@pytest.mark.integration
def test_audit_keeps_falsifying_case_and_requires_complete_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in ("gcc", "castxml", "readelf")
    ):
        pytest.skip("requires Linux x86-64 with GCC, CastXML and readelf")
    out = tmp_path / "audit"
    assert compatibility_audit.run(out, "gcc", "c17", "castxml", sycl_host=False)
    report = json.loads((out / "audit.json").read_text())
    assert report["operation"] in report["inventory"]["operations"]
    assert report["sycl"]["host_controls"] is None
    assert report["sycl"]["device_execution"] == "not exercised"
    selection = report["retention"]
    assert selection["retain_full_matrix"]
    assert selection["lost_with_two"] == ["multi-edit-mask"]
    assert selection["lost_with_three"] == []
    assert selection["checker_transfer"] == "unproved"
    audit = report["detector"]
    # Recheck the serialized certificate independently of proposal search.
    cert = report["selection_certificate"]
    selection_certificate.verify(audit, cert)
    assert report["selection_unavailable"] is None
    assert {k: v["minimum"] for k, v in cert["objectives"].items()} == {
        "faults": 1,
        "faults_and_address": 2,
        "pinned": 3,
    }
    assert cert["profile"] == report["profile"]
    assert report["configuration_basis"]["reference_rows"] == 64
    assert report["configuration_basis"]["retain_full_grid"]
    assert report["detector_transfer"]["checker_transfer"] == "unproved"
    # A failed control must invalidate the certificate even if all 144
    # comparisons still pass. Preserve the evidence for investigation.
    audit["controls"]["stale-alias"]["matched"] = False
    monkeypatch.setattr(
        compatibility_audit.detector_audit, "campaign", lambda *args: audit
    )
    failed = tmp_path / "failed"
    assert not compatibility_audit.run(failed, "gcc", "c17", "castxml", sycl_host=False)
    rejected = json.loads((failed / "audit.json").read_text())
    assert rejected["selection_certificate"] is None
    assert rejected["selection_unavailable"]
    assert not rejected["checks"]["baseline_and_controls"]
    assert rejected["detector"] == audit
    audit["trials"].pop()
    with pytest.raises(ValueError, match="missing"):
        compatibility_audit.retention(audit)
