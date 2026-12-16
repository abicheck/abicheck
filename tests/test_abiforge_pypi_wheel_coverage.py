# SPDX-License-Identifier: Apache-2.0
"""The wheel inventory survives packaging-version changes without hiding files."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile

import pytest

from abiforge.run.pypi_wheel_coverage import file_changes, inventory


def _wheel(root: Path, version: str, value: bytes) -> Path:
    stem = f"vendor-abi-{version}".replace("vendor-abi", "vendor_abi")
    path = root / f"{stem}-py3-none-any.whl"
    with ZipFile(path, "w") as wheel:
        wheel.writestr(f"{stem}.data/data/include/api.hpp", "struct Probe {};")
        wheel.writestr(f"{stem}.data/headers/include.inc", value)
        wheel.writestr(f"{stem}.data/data/lib/device.bc", b"BC\xc0\xde" + value)
        wheel.writestr(f"{stem}.dist-info/METADATA", f"Version: {version}")
        wheel.writestr(f"vendor_abi/include/{version}.inc", value)
    return path


def test_inventory_diff_preserves_scheme_and_payload_identity(tmp_path: Path) -> None:
    old = inventory(_wheel(tmp_path, "1.0", b"old"))
    new = inventory(_wheel(tmp_path, "2.0", b"new"))
    assert file_changes(old, new) == {
        ".data/data/lib/device.bc": "modified",
        ".data/headers/include.inc": "modified",
        ".dist-info/METADATA": "modified",
        "vendor_abi/include/1.0.inc": "removed",
        "vendor_abi/include/2.0.inc": "added",
    }
    assert old[".data/data/include/api.hpp"].kind == "header_tree"
    assert new[".data/data/lib/device.bc"].kind == "llvm_bitcode"
    assert new[".data/data/include/api.hpp"].source.startswith("vendor_abi-2.0.data/")


@pytest.mark.parametrize("member", ["../api.h", "/api.h", "dir//api.h"])
def test_unsafe_wheel_member_cannot_become_a_comparison_input(
    tmp_path: Path, member: str
) -> None:
    wheel = tmp_path / "vendor_abi-1.0-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr(member, "")
    with pytest.raises(ValueError, match="invalid wheel member path"):
        inventory(wheel)


@pytest.mark.integration
def test_compiler_option_reaches_checker_and_compiler(tmp_path: Path) -> None:
    import json
    import shutil
    import subprocess
    import sys

    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires Clang")
    wheels = []
    for version, operator in (("1.0", "=="), ("2.0", ">=")):
        stem = f"probe-{version}"
        wheel = tmp_path / f"{stem}-py3-none-any.whl"
        with ZipFile(wheel, "w") as archive:
            archive.writestr(
                f"{stem}.data/data/include/api.hpp",
                "#include <vendor_contract>\n"
                f"template<int N> struct Probe {{ static_assert(N {operator} VENDOR_BOUND); }};",
            )
            archive.writestr(
                "probe/vendor/include/vendor_contract", "#define VENDOR_BOUND BOUND\n"
            )
        wheels.append(wheel)
    client = tmp_path / "client.cpp"
    client.write_text("Probe<5> p;\n", encoding="utf-8")
    out = tmp_path / "out"
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "abiforge.run.pypi_wheel_coverage",
            *map(str, wheels),
            "--out",
            str(out),
            "--clang",
            clang,
            "--std",
            "c++20",
            "--header",
            ".data/data/include/api.hpp",
            "--compiler-option=-DBOUND=4",
            "--consumer",
            str(client),
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    receipt = json.loads((out / "receipt.json").read_text(encoding="utf-8"))
    result = receipt["headers"][".data/data/include/api.hpp"]["cpu"]
    assert [
        result["consumers"][str(client)][label]["exit"] for label in ("old", "new")
    ] == [1, 0]
    report = json.loads(Path(result["report"]).read_text(encoding="utf-8"))
    assert any(row["kind"] == "static_assert_changed" for row in report["changes"])
