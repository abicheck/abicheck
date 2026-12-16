# SPDX-License-Identifier: Apache-2.0
"""Wheel release comparisons resolve native SDK includes on each side."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from abicheck.extract.packages import WheelExtractor
from abicheck.extract.wheel_layout import find_wheel_include_roots
from tests._abicheck_subprocess import abicheck_command, abicheck_env


def _wheel(root: Path, name: str, version: str, files: dict[str, str | bytes]) -> Path:
    stem = f"{name}-{version}"
    path = root / f"{stem}-py3-none-linux_x86_64.whl"
    with ZipFile(path, "w") as wheel:
        wheel.writestr(f"{stem}.dist-info/WHEEL", "Wheel-Version: 1.0\n")
        wheel.writestr(
            f"{stem}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n"
        )
        for member, content in files.items():
            wheel.writestr(member.replace("{stem}", stem), content)
    return path


def test_only_matching_wheel_schemes_supply_include_roots(tmp_path: Path) -> None:
    wheel = _wheel(
        tmp_path,
        "example",
        "1",
        {
            "{stem}.data/data/include/pkg/a.h": "",
            "{stem}.data/data/Library/include/pkg/win.h": "",
            "{stem}.data/headers/pkg/b.hpp": "",
            "unrelated.data/data/include/c.h": "",
        },
    )
    target = tmp_path / "extracted"
    WheelExtractor().extract(wheel, target)
    assert find_wheel_include_roots(target) == [
        target / "example-1.data/data/include",
        target / "example-1.data/data/Library/include",
        target / "example-1.data/headers",
    ]


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF library")
@pytest.mark.parametrize("separate", [False, True], ids=["embedded", "companion"])
@pytest.mark.parametrize("changed", [False, True], ids=["control", "wider-record"])
def test_wheel_headers_reach_release_compare(
    tmp_path: Path, separate: bool, changed: bool
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("needs clang++")
    library = tmp_path / "libprobe.so"
    subprocess.run(
        [clang, "-x", "c++", "-shared", "-fPIC", "-", "-o", str(library)],
        input='struct Probe { int a; }; extern "C" int probe(Probe* p) { return p->a; }',
        text=True,
        check=True,
    )
    wheels = []
    headers = []
    for version in ("1.0", "2.0"):
        field = "long added;" if changed and version == "2.0" else ""
        include = {
            "{stem}.data/data/include/pkg/api.h": '#pragma once\n#include <pkg/detail/probe.hpp>\nextern "C" int probe(Probe*);',
            "{stem}.data/data/include/pkg/detail/probe.hpp": f"#pragma once\nstruct Probe {{ int a; {field} }};",
        }
        files = {"{stem}.data/data/lib/libprobe.so": library.read_bytes()}
        if separate:
            headers.append(_wheel(tmp_path, "probe_devel", version, include))
        else:
            files.update(include)
        wheels.append(_wheel(tmp_path, "probe", version, files))

    report = tmp_path / "result.json"
    argv = ["--set", "compile.frontend=clang", "-o", f"json={report}"]
    for side, header in zip(("old", "new"), headers, strict=separate):
        argv += ["--header", f"{side}={header}"]
    proc = subprocess.run(
        abicheck_command("compare", *wheels, *argv),
        env=abicheck_env(),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == (4 if changed else 0), proc.stderr
    lib = json.loads(report.read_text())["libraries"][0]
    assert lib["input_provenance"]["old"]["frontend"] == "clang"
    assert lib["input_provenance"]["new"]["frontend"] == "clang"
    size_changed = any(
        finding["kind"] == "type_size_changed" and finding["symbol"] == "Probe"
        for finding in lib.get("findings", [])
    )
    assert size_changed == changed
