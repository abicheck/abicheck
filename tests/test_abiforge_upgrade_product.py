# SPDX-License-Identifier: Apache-2.0
"""A release receipt, a synthetic loss and a skipped toolchain are distinct facts."""

from __future__ import annotations

import csv
import gzip
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.finding import Finding
from abiforge.run import (
    c_abi_l2,
    upgrade_product as gate,
    upgrade_product_records as records,
)
from abiforge.run.onedal_release_matrix import PRODUCT
from abiforge.run.onedal_variant_loss import SONAME


def _receipt(name: str) -> Any:
    return json.loads((PRODUCT / f"{name}.json").read_text())


def test_major_retention_is_not_loader_success() -> None:
    data = records.recorded()
    matrix = data["cpu_matrix"]
    assert matrix[records.BASE]["present_obligations"] == 3521
    assert matrix[records.BASE]["present_provider_symbol_pairs"] == 2784
    assert matrix[records.MINOR]["absent_obligations"] == 0
    assert matrix[records.MAJOR]["present_obligations"] == 1840
    assert matrix[records.MAJOR]["present_provider_symbol_pairs"] == 1588
    assert len(data["sha256"]) == 8
    assert len(data["dpc_minor_withdrawals"]) == 4
    assert len(data["cpu_mutants"]) == 6
    for release, clients in data["clients"].items():
        for key, count in (("cpu_exits", 4), ("sycl_opencl_cpu_exits", 6)):
            assert len(clients[key]) == count
            assert set(clients[key].values()) == {
                127 if release == records.MAJOR else 0
            }


def test_same_size_matrix_with_wrong_provider_is_rejected() -> None:
    with gzip.open(PRODUCT / "release-matrix.csv.gz", "rt") as stream:
        rows = list(csv.DictReader(stream))
    rows[0]["baseline_provider"] = "libwrong.so.3"
    with pytest.raises(ValueError, match="SDK ledgers"):
        records._matrix(rows)


def test_client_outcome_requires_release_bound_provider_and_selector() -> None:
    cpu = _receipt("release-clients")
    sycl = _receipt("device-release-matrix")
    with pytest.raises(ValueError, match="release/client pair"):
        records._clients(cpu, sycl[:-1] + [sycl[0]])
    row = next(r for r in sycl if r["package"] == records.MINOR)
    row["providers"][records.DPC_SONAME] = (
        f"/tmp/{records.BASE}/lib/{records.DPC_SONAME}"
    )
    with pytest.raises(ValueError, match="SYCL provider"):
        records._clients(cpu, sycl)
    row["device_selector"] = "level_zero:gpu"
    with pytest.raises(ValueError, match="SYCL witness"):
        records._clients(cpu, sycl)
    cpu[records.MAJOR]["providers"][SONAME] = SONAME
    with pytest.raises(ValueError, match="CPU provider"):
        records._clients(cpu, _receipt("device-release-matrix"))


def test_losses_are_bound_to_exact_relocations_and_overloads() -> None:
    variants = _receipt("variant-loss")
    surface = _receipt("export-surface")
    removed = _receipt("minor-dpc-withdrawals")
    variants["C1"]["exits"]["C2"] = 127
    with pytest.raises(ValueError, match="collateral"):
        records._withdrawals(variants, removed, surface)
    variants = _receipt("variant-loss")
    removed[0]["symbol"] += "i"
    with pytest.raises(ValueError, match="overload"):
        records._withdrawals(variants, removed, surface)


def test_verdict_without_exact_cause_is_insufficient() -> None:
    findings = tuple(
        Finding("FUNC_VISIBILITY_CHANGED", records.CPU[tag], impact="BREAKING")
        for tag in ("C1", "C2")
    )
    result = Judgement("BREAKING", frozenset(), frozenset(), findings)
    with pytest.raises(ValueError, match="wrong breaking attribution"):
        gate._check(result, "C1", records.CPU["C1"])
    with pytest.raises(ValueError, match="false positive"):
        gate._check(result, "control", None)


def test_selected_foreign_provider_must_complete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(c_abi_l2, "run", lambda *_: {"cases": {}})
    with pytest.raises(ValueError, match="incomplete foreign"):
        gate._foreign(tmp_path, "castxml", ("go",))
    monkeypatch.setattr(c_abi_l2, "native_glibc_version", lambda: "glibc")
    receipt = tmp_path / "receipt.json"
    receipt.write_text("{}")
    with pytest.raises(ValueError, match="distinct"):
        gate.run(tmp_path, foreign=("go", "go"))
    assert not receipt.exists()


@pytest.mark.integration
@pytest.mark.skipif(
    not c_abi_l2.native_glibc_version()
    or not all(shutil.which(tool) for tool in ("gcc", "castxml", "readelf")),
    reason="native glibc Linux x86-64 GCC and CastXML required",
)
def test_projected_export_losses_are_selective(tmp_path: Path) -> None:
    report = gate.run(tmp_path)
    assert report == json.loads((tmp_path / "receipt.json").read_text())
    assert report["summary"] == {
        "recorded_cpu_obligations": 3521,
        "recorded_cpu_replays": 12,
        "recorded_sycl_replays": 18,
        "projected_withdrawals": 10,
        "projected_controls": 2,
        "foreign_profiles": [],
        "foreign_cases": 0,
    }
    assert not report["fresh"]["foreign"]
    for language in gate.FOREIGN:
        assert f"Foreign provider not selected: {language}" in report["exclusions"]
    for name, group in report["fresh"]["projections"].items():
        assert len(group["old_exits"]) == (6 if name == "cpu" else 4)
        assert set(group["old_exits"].values()) == {0}
        for variant, row in group["cases"].items():
            assert row["client_exits"] == {
                tag: 127 if tag == variant else 0 for tag in group["old_exits"]
            }
            if variant == "control":
                assert row["verdict"] == "NO_CHANGE" and not row["findings"]
            else:
                assert row["verdict"] == "BREAKING"
                assert {
                    f["symbol"] for f in row["findings"] if f["impact"] == "BREAKING"
                } == {row["withdrawn"]}
