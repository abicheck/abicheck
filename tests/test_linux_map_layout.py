"""Exercise every directed transition through the real L2 scanner."""

import json
import os
import platform
import shutil
import subprocess
import sys

import pytest

from abiforge.run import linux_map_layout


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_frozen_array_layout_map(backend, tmp_path, monkeypatch):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires the Linux x86-64 ABI")
    for program in ("gcc", "readelf", backend):
        if not shutil.which(program):
            pytest.skip(f"missing {program}")
    output = tmp_path / "map.json"
    monkeypatch.setattr(
        sys, "argv", ["linux_map_layout", str(output), "--backend", backend]
    )
    linux_map_layout.main()

    results = json.loads(output.read_text())["results"]
    assert len({(tuple(row["old"]), tuple(row["new"])) for row in results}) == 64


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
    script = linux_map_layout.MAP.parent / probe
    subprocess.run(
        [sys.executable, script, tmp_path / "results.json", "--backend", backend],
        env={**os.environ, "PYTHONPATH": str(linux_map_layout.MAP.parents[2])},
        check=True,
    )
