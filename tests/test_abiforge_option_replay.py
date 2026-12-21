# SPDX-License-Identifier: Apache-2.0
"""Help triage and the independent strict Linux L2 interaction oracle."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.model.option_mechanisms import classify, route
from abiforge.run import option_replay as options


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("-mabi=", "argument-transport"),
        ("-mabi=quadword-atomics", "target-options"),
        ("-fpack-struct=<value>", "record-layout"),
        ("-fno-pack-struct", "record-layout"),
        ("-fpack-struct-unknown", "unclassified"),
        ("-fno-short-enums", "scalar-representation"),
        ("-D<macro>[=<val>]", "public-declarations"),
        ("-D", "public-declarations"),
        ("-stdlib=<value>", "cxx-abi"),
        ("-fno-rtti", "cxx-abi"),
        ("-Wl,<options>", "exports-and-linkage"),
        ("-Wa,<arg>", "driver-forwarding"),
        ("-Wabi-tag", "diagnostics"),
        ("-march=<value>", "target-and-vector-abi"),
    ],
)
def test_route_uses_the_help_spelling(name: str, category: str) -> None:
    assert route(name, ["driver"])[0] == category


def test_candidate_mechanisms_and_measured_values_are_independent() -> None:
    inventory = {
        "-fshort-enums": ["c++", "c"],
        "-fshort-wchar": ["driver"],
        "-Wabi-tag": ["warnings"],
        "-funknown": ["driver"],
    }
    result = classify(inventory, {"-fshort-enums", "-funknown"})
    assert result["basis"] == {"candidate": 2, "family": 1, "unknown": 1}
    assert result["rows"].keys() == inventory.keys()
    assert result["rows"]["-fshort-enums"]["groups"] == ["c++", "c"]
    assert result["pending_candidates"] == ["-fshort-wchar"]
    assert result["rows"]["-funknown"]["value_measured"]
    with pytest.raises(ValueError, match="outside"):
        classify(inventory, {"-fnew"})


def test_combined_break_cannot_mask_an_import_or_lose_dual_abi_evidence() -> None:
    grid = options._grid(options._CXX)
    old, combined = grid[0], grid[-1]
    assert combined.client == {options._CALL: "unbound", options._ENTRY: "unbound"}
    findings = [
        {"kind": "FUNC_VISIBILITY_CHANGED", "symbol": sym, "impact": "BREAKING"}
        for sym in old.client
    ]
    report = {"verdict": "BREAKING", "findings": findings}
    with pytest.raises(ValueError, match="dual ABI"):
        options._judge(options._CXX, old, combined, report)
    findings.append(
        {
            "kind": "GLIBCXX_DUAL_ABI_CHANGED",
            "symbol": "<glibcxx-dual-abi>",
            "impact": "BREAKING",
        }
    )
    assert options._judge(options._CXX, old, combined, report) == "TP"
    for row in findings[:2]:
        with pytest.raises(ValueError, match="missing imports"):
            options._judge(
                options._CXX,
                old,
                combined,
                {"verdict": "BREAKING", "findings": [row, findings[-1]]},
            )


def test_packing_needs_exact_size_and_no_false_alarm_on_the_cap_control() -> None:
    old, short, _, combined, control, _ = options._grid(options._C)
    assert [row.size for row in [old, short, combined, control]] == [12, 8, 6, 12]
    bad = {
        "verdict": "BREAKING",
        "findings": [
            {
                "kind": "SYMBOL_SIZE_CHANGED",
                "impact": "BREAKING",
                "symbol": "message",
                "old_value": "12",
                "new_value": "8",
            }
        ],
    }
    with pytest.raises(ValueError, match="wrong object or size"):
        options._judge(options._C, old, combined, bad)
    with pytest.raises(ValueError, match="false alarm"):
        options._judge(options._C, old, control, bad)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(
        shutil.which(exe)
        for exe in ("gcc", "g++", "clang", "clang++", "nm", "readelf", "castxml")
    ),
    reason="needs Linux x86-64 GCC, Clang, CastXML and binutils",
)
def test_l2_actual_replacements_and_tampered_receipts(tmp_path: Path) -> None:
    report = options.replay(tmp_path, "castxml")
    assert report["counts"] == {"gcc": {"TP": 7, "TN": 4}, "clang": {"TP": 7, "TN": 4}}
    with pytest.raises(ValueError, match="frontend"):
        options.validate(report, "clang")
    for driver in ("gcc", "clang"):
        rows = report["producers"][driver]["enum-packing"]["rows"]
        assert rows["pack1-short0"]["client"] == {"read_byte": 0}
        assert rows["pack1-short1"]["client"] == {"read_byte": -1}
        rows["pack1-short1"]["client"]["read_byte"] = 81
        with pytest.raises(ValueError, match="invalid witness"):
            options.validate(report, "castxml")
        rows["pack1-short1"]["client"]["read_byte"] = -1
    report["producers"]["clang"]["private-string"]["rows"].pop("abi0-hidden")
    with pytest.raises(ValueError, match="wrong domain"):
        options.validate(report, "castxml")
