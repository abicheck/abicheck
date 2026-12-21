# SPDX-License-Identifier: Apache-2.0
"""Join the committed oneDAL receipts by release, provider and client.

Presence in the corresponding .so.4 is a name lookup, not loadability of a
.so.3 client. The DPC withdrawals are outside the CPU obligation denominator.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from collections import Counter
from typing import Any

from abiforge.run.onedal_release_matrix import PRODUCT, obligations
from abiforge.run.onedal_variant_loss import OWNER, SONAME, VARIABLE

BASE, MINOR, MAJOR = RELEASES = ("dal-2025.9.0", "dal-2025.11.0", "dal-2026.2.0")
CPU = {tag: OWNER + tag + "Ev" for tag in ("C1", "C2", "D0", "D1", "D2")}
CPU["data"] = VARIABLE
DPC_SONAME = "libonedal_dpc.so.3"
CPU_CLIENTS = {"collection": "", "key_value": "", "delete_base": "", "variable": "4096"}
SYCL_CLIENTS = {
    "event": "shared 256/256\nhost 256/256\ndevice 256/256",
    "buffer": "",
    "csr": "",
    "ownership": "",
    "dependency": "42",
    "spmd": "",
}
_CPU_DEPS = {SONAME, "libonedal_thread.so.3"}
_SYCL_DEPS = _CPU_DEPS | {DPC_SONAME, "libonedal_parameters_dpc.so.3"}
_RECEIPTS = (
    "release-clients.json",
    "device-release-matrix.json",
    "minor-dpc-withdrawals.json",
    "variant-loss.json",
    "export-surface.json",
)


def _matrix(rows: list[dict[str, str]]) -> dict[str, Any]:
    expected = {
        (r["kind"], r["detail"], provider, r["symbol"], r["key"])
        for r in obligations()  # type: ignore[no-untyped-call]
        for provider in r["providers"].split(",")
    }
    actual = {
        (r["kind"], r["detail"], r["baseline_provider"], r["symbol"], r["declaration"])
        for r in rows
    }
    if expected != actual or len(rows) != len(expected) or len(rows) != 3521:
        raise ValueError("oneDAL release matrix does not match the SDK ledgers")
    if any(
        r[BASE] != "1" or r[MINOR] != "1" or r[MAJOR] not in {"0", "1"} for r in rows
    ):
        raise ValueError("unexpected release presence")
    result = {}
    for release in RELEASES:
        present = [r for r in rows if r[release] == "1"]
        pairs = {(r["baseline_provider"], r["symbol"]) for r in present}
        # Repeated mentions of an export must agree on its presence.
        absent = {
            (r["baseline_provider"], r["symbol"]) for r in rows if r[release] == "0"
        }
        sizes = (1840, 1588) if release == MAJOR else (3521, 2784)
        if (
            (len(present), len(pairs)) != sizes
            or pairs & absent
            or not all((SONAME, name) in pairs for name in CPU.values())
        ):
            raise ValueError(f"{release}: inconsistent CPU export presence")
        result[release] = {
            "provider_major": 4 if release == MAJOR else 3,
            "present_obligations": len(present),
            "absent_obligations": len(rows) - len(present),
            "present_by_kind": dict(Counter(r["kind"] for r in present)),
            "present_provider_symbol_pairs": len(pairs),
        }
    return result


def _clients(cpu: dict[str, Any], sycl: list[dict[str, Any]]) -> dict[str, Any]:
    expected = {(rel, client) for rel in RELEASES for client in SYCL_CLIENTS}
    devices = {(r["package"], r["client"]): r for r in sycl}
    if (
        set(cpu) != set(RELEASES)
        or len(devices) != len(sycl)
        or devices.keys() != expected
    ):
        raise ValueError("missing, duplicate or unexpected release/client pair")
    result = {}
    for release in RELEASES:
        major = release == MAJOR
        providers = {name: "not found" if major else name for name in _CPU_DEPS}
        if cpu[release]["providers"] != providers:
            raise ValueError(f"{release}: wrong CPU provider")
        # Exclude separately injected ownership mutations from release outcomes.
        cpu_exits = {}
        for client, output in CPU_CLIENTS.items():
            case = cpu[release]["cases"][client]
            if case != {"exit": 127 if major else 0, "stdout": "" if major else output}:
                raise ValueError(f"{release}: wrong CPU outcome for {client}")
            cpu_exits[client] = case["exit"]
        sycl_exits = {}
        for client, output in SYCL_CLIENTS.items():
            row = devices[release, client]
            if row["device_selector"] != "opencl:cpu" or row["matches"] is not True:
                raise ValueError(f"{release}: invalid SYCL witness for {client}")
            if major:
                if (
                    row["exit"] != 127
                    or row.get("missing_soname") != DPC_SONAME
                    or row.get("providers")
                ):
                    raise ValueError(f"{release}: expected missing {DPC_SONAME}")
            elif (
                row["exit"] != 0
                or row["stdout"] != output
                or row["stderr"]
                or row["providers"]
                != {p: f"/tmp/{release}/lib/{p}" for p in _SYCL_DEPS}
            ):
                raise ValueError(
                    f"{release}: wrong SYCL provider or outcome for {client}"
                )
            sycl_exits[client] = row["exit"]
        result[release] = {
            "loader": "missing .so.3" if major else "resolved",
            "cpu_exits": cpu_exits,
            "sycl_opencl_cpu_exits": sycl_exits,
        }
    return result


def _withdrawals(
    variants: dict[str, Any], withdrawn: list[dict[str, Any]], surface: dict[str, Any]
) -> dict[str, str]:
    # Only the CPU name set is used. Its withdrawals are artificial mutants.
    expected = {
        absent: {
            "exits": {tag: 127 if absent == tag else 0 for tag in CPU},
            "checker": "BREAKING" if absent in CPU else "NO_CHANGE",
            "lost_exports": [CPU[absent]] if absent in CPU else [],
        }
        for absent in ("control", *CPU)
    }
    if variants != expected:
        raise ValueError("incorrect CPU variant loss or collateral client failure")
    changes = surface["releases"][MINOR]["provider_changes"]
    if surface["baseline"] != BASE or changes[DPC_SONAME]["removed"] != len(withdrawn):
        raise ValueError("minor withdrawal count disagrees with the export surface")
    # Bind all four measured overloads, including the argument encodings.
    # Only these fixed names are eligible for the projected provider source.
    names = {
        f"csr_{scalar}_{kind}": (
            f"_ZN6oneapi3dal7backend10primitives12set_csr_dataI{scalar}EEN4sycl3_V15event"
            "ERNS5_5queueERNS2_20sparse_matrix_handleEllNS0_2v115sparse_indexingE"
            f"{args}RKSt6vectorIS6_SaIS6_EE"
        )
        for scalar in ("d", "f")
        for kind, args in (
            ("pointer", "PKT_PKlSH_"),
            ("array", "RKNS0_2v25arrayIT_EERKNSE_IlEESL_"),
        )
    }
    if len(withdrawn) != len(names) or {r["symbol"] for r in withdrawn} != set(
        names.values()
    ):
        raise ValueError("incorrect DPC overload inventory")
    for row in withdrawn:
        if row["exits"] != {BASE: 0, MINOR: 127} or row["detected_removal"] is not True:
            raise ValueError("invalid DPC minor withdrawal witness")
    return names


def recorded() -> dict[str, Any]:
    """Validate and summarize one fixed release cohort without loading an SDK."""
    receipts = {name: json.loads((PRODUCT / name).read_text()) for name in _RECEIPTS}
    with gzip.open(PRODUCT / "release-matrix.csv.gz", "rt") as stream:
        rows = list(csv.DictReader(stream))
    inputs = (
        *_RECEIPTS,
        "release-matrix.csv.gz",
        "ledger.csv.gz",
        "extended-obligations.csv.gz",
    )
    surface = receipts["export-surface.json"]
    return {
        "product": "oneDAL",
        "sha256": {
            name: hashlib.sha256((PRODUCT / name).read_bytes()).hexdigest()
            for name in inputs
        },
        "cpu_matrix": _matrix(rows),
        "clients": _clients(
            receipts["release-clients.json"], receipts["device-release-matrix.json"]
        ),
        "cpu_mutants": CPU,
        "dpc_minor_withdrawals": _withdrawals(
            receipts["variant-loss.json"],
            receipts["minor-dpc-withdrawals.json"],
            surface,
        ),
        "baseline_unparsed_headers": surface["sdk_inventory"]["unparsed"],
    }
