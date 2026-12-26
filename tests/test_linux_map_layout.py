"""Exercise every directed transition through the real L2 scanner."""

import itertools
import json
import os
import platform
import shutil
import subprocess
import sys

import pytest

from abiforge.model.linux_coverage_map import (
    MAP_FILE,
    layout_transition_coverage,
    obligations,
)
from abiforge.run import linux_map_layout


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("std,cc", [("c17", "gcc"), ("c++17", "g++")])
def test_frozen_array_layout_map(backend, std, cc, tmp_path, monkeypatch):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires the Linux x86-64 ABI")
    for program in (cc, "readelf", backend):
        if not shutil.which(program):
            pytest.skip(f"missing {program}")
    output = tmp_path / "map.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "linux_map_layout",
            str(output),
            "--backend",
            backend,
            "--cc",
            cc,
            "--std",
            std,
        ],
    )
    linux_map_layout.main()

    receipt = json.loads(output.read_text())
    assert receipt["standard"] == std
    assert receipt["coverage"]["address_partition"] == {
        "preserved": 24,
        "offset_only": 24,
        "stride_only": 48,
        "both": 48,
    }
    results = receipt["results"]
    states = itertools.product((False, True), (False, True), (2, 3, 4))
    expected = set(itertools.product(states, repeat=2))
    assert all(len(row["actual"]) == 4 for row in results)
    assert len(results) == len(expected)
    assert {(tuple(row["old"]), tuple(row["new"])) for row in results} == expected
    assert all(row["compatibility_check"]["status"] == "pass" for row in results)

    # The selected run compiles its own three states from the Lean export.
    # Compare independent builds, including actual client values and checker rows.
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--address-witnesses"])
    linux_map_layout.main()
    selected = json.loads(output.read_text())
    assert selected["coverage"]["checker_transfer"] == "unproved"
    assert "address_partition" not in selected["coverage"]
    assert len(selected["results"]) == 2
    assert all(row in results for row in selected["results"])


@pytest.mark.parametrize("defect", ["missing", "duplicate", "unexpected"])
def test_incomplete_layout_receipts_fail(defect):
    states = list(itertools.product((False, True), (False, True), (2, 3, 4)))
    rows = [dict(old=old, new=new) for old, new in itertools.product(states, repeat=2)]
    if defect == "missing":
        rows.pop()
    elif defect == "duplicate":
        rows[-1] = rows[0]
    else:
        rows[-1]["new"] = (False, True, 5)
    with pytest.raises(ValueError, match=defect):
        layout_transition_coverage(rows)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize(
    "probe",
    [
        "member-pointers/checker.py",
        "followup/cpp/map_checker.py",
        "packed_pressure.py",
        "array-delete/checker.py",
        "versioned-template/checker.py",
        "shared-guard/checker.py",
        "tls/checker.py",
        "covariant/checker.py",
        "nested/checker.py",
        "runtime-floor/checker.py",
        "subobjects/checker.py",
        "dual-string/checker.py",
        "rtti-binding/checker.py",
        "varargs/checker.py",
        "field-transport/checker.py",
    ],
)
def test_map_probes(backend, probe, tmp_path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires the Linux x86-64 ABI")
    for program in ("g++", backend):
        if not shutil.which(program):
            pytest.skip(f"missing {program}")
    script = MAP_FILE.parent / probe
    subprocess.run(
        [sys.executable, script, tmp_path / "results.json", "--backend", backend],
        env={**os.environ, "PYTHONPATH": str(MAP_FILE.parents[2])},
        check=True,
    )
    receipt = json.loads((tmp_path / "results.json").read_text())
    if isinstance(receipt, list):
        rows = receipt
    elif "comparisons" in receipt:
        rows = receipt["comparisons"]
    else:
        rows = receipt["rows"]
    verdicts = {row["verdict"] for row in rows}
    assert "NO_CHANGE" in verdicts
    assert (
        "COMPATIBLE_WITH_RISK" if probe.startswith("runtime-floor/") else "BREAKING"
    ) in verdicts


def test_map_reader_accepts_new_ids_and_rejects_duplicates(tmp_path):
    path = tmp_path / "map.md"
    row = "| L5×C10 | Compare a new operation | Keep one input fixed |"
    path.write_text(
        "| Candidate | Operation | Control |\n|---|---|---|\n" + row + "\n",
        encoding="utf-8",
    )
    assert list(obligations(path)) == ["L5×C10"]
    path.write_text(path.read_text(encoding="utf-8") + row + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        obligations(path)


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_linux_map_registry_clients(backend, tmp_path):
    from dataclasses import replace

    from abiforge.model.config import default_config
    from abiforge.model.seeds import MAP_SEED
    from abiforge.operators import applicable
    from abiforge.run.cells import CellContext, run_cell
    from abiforge.run.harness import label_toolchain

    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires the Linux x86-64 ABI")
    if not all(shutil.which(program) for program in ("g++", backend)):
        pytest.skip(f"requires g++ and {backend}")
    ctx = CellContext.at(tmp_path)
    config = replace(
        default_config("c++", label_toolchain("gcc")),
        stripped=True,
        header_backend=backend,
    )
    operators = applicable(MAP_SEED)
    assert len(operators) == 5
    for op in operators:
        cell = run_cell(op, MAP_SEED, config, ctx)
        assert cell.cls == "agree", cell
        assert op.expected <= cell.kinds, cell
        assert all(group & cell.kinds for group in op.any_of), cell
        assert cell.pairs and all(pair.binary_break for pair in cell.pairs), cell
