# SPDX-License-Identifier: Apache-2.0
"""SYCL operation coverage has separate source, artifact and execution scopes."""

import json
from importlib import import_module

from abiforge.model.sycl_operations import WITNESSES, inventory


def test_inventory_is_available_without_a_sycl_toolchain(monkeypatch):
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("ABICHECK_SYCL_TOOLCHAIN", "unavailable")
    result = inventory()
    assert json.loads(json.dumps(result)) == result
    rows = result["operations"]
    operations = {row["operation"]: row for row in rows}
    assert len(operations) == len(rows)
    assert {row["contract"] for row in rows} >= {
        "host-api",
        "device-api",
        "image",
        "kernel-abi",
        "device-abi",
        "launch",
        "runtime",
    }
    assert all(row["unknown"] and row["oracle"] for row in rows)
    assert {r["operation"] for r in rows if r["host_only_control"]} == {
        "enumerate-kernels",
        "inspect-registered-argument",
        "resolve-adapter",
    }
    capture = operations["pass-capture"]
    assert capture["profile"] != operations["inspect-parameters"]["profile"]
    assert capture["subject"] == operations["submit-work-group"]["subject"]
    assert capture["edits"] != operations["submit-work-group"]["edits"]


def test_witnesses_link_to_real_campaigns_and_declared_edits():
    from abiforge.run import sycl_dpcpp, sycl_headers

    headers = {edit.name: edit for edit in sycl_headers.HEADER_EDITS}
    for witness in WITNESSES:
        module, function = witness.campaign.split(".")
        runner = import_module(f"abiforge.run.{module}")
        assert callable(getattr(runner, function))
        if runner is sycl_headers:
            for name in witness.edits:
                assert headers[name].device_only == (
                    witness.obligation.contract == "device-api"
                )
        elif runner is sycl_dpcpp:
            for name in witness.edits:
                assert sycl_dpcpp.EDIT_BY_NAME[name].consumer in {"runs", "fails"}
