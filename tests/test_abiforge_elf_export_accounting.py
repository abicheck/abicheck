# SPDX-License-Identifier: Apache-2.0
"""Compare per-name ELF accounting against independently compiled exports."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from abiforge.run.elf_export_accounting import account


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="requires GNU ELF tools")
def test_export_accounting_includes_parameter_changes_and_dependency_leaks(tmp_path):
    if not shutil.which("g++") or not shutil.which("readelf"):
        pytest.skip("requires g++ and GNU readelf")
    images = []
    for side, argument, extra in (
        ("old", "int", "template void std::vector<int>::reserve(size_t);"),
        ("new", "long", ""),
    ):
        library = tmp_path / f"{side}.so"
        subprocess.run(
            [
                "g++",
                "-g",
                "-shared",
                "-fPIC",
                "-O0",
                "-x",
                "c++",
                "-",
                "-Wl,--no-as-needed",
                "-lstdc++",
                "-o",
                str(library),
            ],
            input=(
                "#include <vector>\n#include <stddef.h>\n"
                f"namespace sdk {{ long execute({argument} x) {{ return x; }} }}\n"
                f"{extra}\n"
            ),
            text=True,
            check=True,
        )
        images.append(library)

    result = account(*images, tmp_path / "report", 60)
    assert result["status"] == "measured"
    attributed = result["attributed"]
    assert attributed["_ZN3sdk7executeEi"] == ["func_params_changed"]
    assert attributed["_ZNSt6vectorIiSaIiEE7reserveEm"] == [
        "symbol_leaked_from_dependency_changed"
    ]
