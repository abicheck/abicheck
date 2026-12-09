# SPDX-License-Identifier: Apache-2.0
"""Check reserved record and enum names in explicitly declared headers."""

import json
import shutil
import subprocess
import sys

import pytest

from abiforge.model.single_factors import HEADERS


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
def test_reserved_types_in_declared_header_are_compared(tmp_path, backend):
    clang = shutil.which("clang++")
    if clang is None or (backend == "castxml" and shutil.which("castxml") is None):
        pytest.skip(f"requires clang++ and the {backend} header backend")

    edit = next(
        item for item in HEADERS if item.name == "declared-header-reserved-types"
    )
    dependency = tmp_path / "dependency.hpp"
    dependency.write_text("struct __Dependency {}; enum __DependencyMask { bit = 1 };")
    snapshots = []
    for name, source in (("old", edit.before), ("new", edit.after)):
        header = tmp_path / f"{name}.hpp"
        header.write_text('#include "dependency.hpp"\n' + source)
        client = subprocess.run(
            [clang, "-x", "c++", "-std=c++17", "-fsyntax-only", "-"],
            input=f'#include "{header}"\n{edit.client}\n',
            text=True,
            capture_output=True,
            check=False,
        )
        assert (client.returncode == 0) == (name == "old"), client.stderr
        output = tmp_path / f"{name}.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                "-H",
                str(header),
                "--set",
                f"compile.frontend={backend}",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++17",
                "-o",
                str(output),
            ],
            check=True,
        )
        sections = json.loads(output.read_text())["sections"]
        names = {
            row["name"]
            for section, key in (("types", "types"), ("declarations", "enums"))
            for row in sections[section]["payload"][key]
        }
        assert {"__Mask", "__State"} <= names
        assert {"__Dependency", "__DependencyMask"}.isdisjoint(names)
        snapshots.append(output)

    result = tmp_path / "compare.json"
    comparison = subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            *map(str, snapshots),
            "--contract",
            "all",
            "-o",
            f"json={result}",
        ],
        check=False,
    )
    assert comparison.returncode == 4
    report = json.loads(result.read_text())
    assert report["verdict"] == "BREAKING"
    assert {(change["kind"], change["symbol"]) for change in report["changes"]} == {
        ("type_field_removed", "__State"),
        ("type_size_changed", "__State"),
        ("type_alignment_changed", "__State"),
        ("enum_member_value_changed", "__Mask::output"),
    }
