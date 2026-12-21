# SPDX-License-Identifier: Apache-2.0
"""The inventory counts spellings separately from effects and checker verdicts."""

from __future__ import annotations

import csv
import json
import platform
import shutil
import sys
from pathlib import Path

import pytest

from abiforge.model.compiler_inventory import OptionInventory
from abiforge.model.upgrade_inventory import PROBES, Probe, effect
from abiforge.run import upgrade_inventory as inventory
from abiforge.run.compiler_option_coverage import _HISTORICAL


def test_non_vacuous_oracles() -> None:
    by_name = {p.name: p for p in PROBES}
    assert len(by_name) == len(PROBES)
    assert all(p.old != p.new for p in PROBES)
    assert effect(by_name["packing"], 16, 10) == "size-changed"
    assert effect(by_name["visibility"], True, False) == "export-lost"
    assert effect(by_name["visibility"], True, True) == "same-observation"
    with pytest.raises(ValueError, match="missing baseline"):
        effect(by_name["visibility"], False, False)
    with pytest.raises(ValueError, match="positive object sizes"):
        effect(by_name["packing"], True, 1)


def test_archive_does_not_transfer_verdicts_between_targets() -> None:
    directory = _HISTORICAL
    with (directory / "profiles.csv").open(newline="") as stream:
        profile = next(p for p in csv.DictReader(stream) if p["backend"] == "castxml")
    identity: OptionInventory = {
        "compiler": profile["compiler"],
        "target": profile["target"],
        "options": {},
    }
    archive = inventory._archive(identity, directory)
    observations = archive["observations"]
    assert archive["matched"]
    assert any(
        r["flag"] == "-fpack-struct=2" and r["evidence"] == "headers-with-flags"
        for r in observations
    )
    assert any(
        r["evidence"] == "dwarf-fallback" and r["checker_verdict"] == "UNAVAILABLE"
        for r in observations
    )
    identity["target"] = "aarch64-linux-gnu"
    assert inventory._archive(identity, directory) == {
        "matched": False,
        "observations": [],
    }


def test_help_is_not_proof(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    options: dict[str, list[str]] = {
        "-D": [],
        "-flto": [],
        "-mabi=quadword-atomics": [],
    }
    monkeypatch.setattr(
        inventory,
        "option_inventory",
        lambda *a, **kw: {
            "compiler": "unknown",
            "target": "x86_64-linux-gnu",
            "options": options,
        },
    )

    def fake_probe(
        work: Path, compiler: str, probe: Probe, options: dict[str, list[str]]
    ) -> dict[str, str | None]:
        if probe.name == "lto-export-control":
            return {"spelling": "-flto", "result": "build-failed"}
        return {
            "spelling": "-D" if "-D" in probe.spellings else None,
            "result": "size-changed",
        }

    monkeypatch.setattr(inventory, "_probe", fake_probe)
    result = inventory._inventory("clang++", tmp_path, None)
    assert result["measured_spellings"] == ["-D"]
    assert result["unmeasured_spellings"] == ["-flto", "-mabi=quadword-atomics"]
    assert result["counts"]["fresh_measured_spellings"] == 1
    assert result["counts"]["candidate_spellings"] == 2
    assert result["counts"]["pending_candidates"] == 1
    assert result["mechanisms"]["pending_candidates"] == ["-flto"]
    assert result["mechanisms"]["rows"].keys() == options.keys()
    with pytest.raises(ValueError, match="does not match"):
        inventory._inventory("clang++", tmp_path, {"compiler": "other"})


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("g++", "clang++", "readelf", "nm")),
    reason="requires native Linux x86-64 GCC, Clang and binutils",
)
def test_native_inventory_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    output = tmp_path / "reports" / "evidence.json"
    monkeypatch.setattr(sys, "argv", ["upgrade_inventory", str(output)])
    inventory.main()
    report = json.loads(output.read_text())
    assert report["scope"]["strict_linux_l2"] == "unmeasured"
    assert set(report["drivers"]) == {"g++", "clang++"}
    for driver in report["drivers"].values():
        counts = driver["counts"]
        assert counts["advertised_spellings"] == len(
            set(driver["measured_spellings"] + driver["unmeasured_spellings"])
        )
        assert (
            counts["measured_spellings_union"] + counts["unmeasured_spellings"]
            == counts["advertised_spellings"]
        )
        assert counts["unmeasured_spellings"] > 0
        routes = driver["mechanisms"]
        assert sum(routes["basis"].values()) == counts["advertised_spellings"]
        assert {s for s, row in routes["rows"].items() if row["value_measured"]} == set(
            driver["measured_spellings"]
        )
        rows = driver["elf_probes"]
        for key, sizes in {
            "packing": (16, 10),
            "enum": (4, 1),
            "wchar": (4, 2),
            "long-double": (16, 8),
            "bitfields": (4, 12),
            "feature-macro": (4, 8),
            "undefine-feature": (8, 4),
            "libstdcxx-string": (32, 8),
            "libstdcxx-debug-vector": (24, 56),
            "avx2-macro": (16, 32),
            "architecture-macro": (16, 32),
        }.items():
            assert (rows[key]["old"], rows[key]["new"]) == sizes
            assert rows[key]["result"] == "size-changed"
        for key in ("rtti", "visibility", "version-script"):
            assert rows[key]["result"] == "export-lost"
        assert rows["tuning-control"]["result"] == "same-observation"
        assert rows["throw"]["result"] == "build-failed"
        assert "exception" in rows["throw"]["diagnostic"]
        assert rows["lto-export-control"]["result"] in {
            "same-observation",
            "build-failed",
        }
    machine = report["gcc_calling_convention"]["rows"]
    assert {r["observation"]["register_result"] for r in machine.values()} == {
        1234,
        4356,
    }
    assert {r["observation"]["binary_verdict"] for r in machine.values()} == {
        "NO_CHANGE"
    }
    assert any(
        r["observation"]["build_checker"]["verdict"] == "COMPATIBLE_WITH_RISK"
        for r in machine.values()
    )
