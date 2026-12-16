# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.extract.wheel_tags import parse_wheel_abi3_floor


@pytest.mark.parametrize(
    ("filename", "floor"),
    [
        ("demo-1.0-cp310-abi3-win_amd64.whl", (3, 10)),
        ("demo-1.0-1-cp311.cp39-cp311.abi3-manylinux2014_x86_64.whl", (3, 9)),
        ("demo-1.0-cp312-cp312-win_amd64.whl", None),
        ("demo-1.0-cp315-abi3t-win_amd64.whl", None),
        ("demo-1.0-pp39-abi3-win_amd64.whl", None),
        ("invalid-cp39-abi3-win_amd64.whl", None),
    ],
)
def test_wheel_abi3_floor(filename: str, floor: tuple[int, int] | None) -> None:
    assert parse_wheel_abi3_floor(filename) == floor


@pytest.fixture
def extensions(tmp_path: Path) -> dict[str, Path]:
    gcc = shutil.which("gcc")
    if sys.platform != "linux" or gcc is None:
        pytest.skip("the wheel fixture requires an ELF compiler")
    binaries = {}
    for package, symbol in (("first", "PyList_New"), ("second", "PyType_GetName")):
        directory = tmp_path / package
        directory.mkdir()
        source = directory / "core.c"
        binary = directory / "_core.abi3.so"
        source.write_text(
            f"extern void *{symbol}(void *);\n"
            f"void *PyInit__core(void) {{ return {symbol}((void *)0); }}\n"
        )
        subprocess.run(
            [gcc, "-shared", "-fPIC", str(source), "-o", str(binary)], check=True
        )
        binaries[f"{package}/{binary.name}"] = binary
    return binaries


def _wheel(tmp_path: Path, tag: str, extensions: dict[str, Path]) -> Path:
    wheel = tmp_path / f"demo-1.0-{tag}-manylinux2014_x86_64.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("demo-1.0.dist-info/METADATA", "Name: demo\nVersion: 1.0\n")
        for path, binary in extensions.items():
            archive.write(binary, path)
    return wheel


def test_audit_abi3_wheel_reports_the_exact_member_and_symbol(
    tmp_path: Path, extensions: dict[str, Path]
) -> None:
    wheel = _wheel(tmp_path, "cp311.cp39-abi3", extensions)
    runner = CliRunner()
    args = ["compare", "--no-baseline", str(wheel)]
    result = runner.invoke(main, [*args, "-o", "json=-"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert {row["display_name"] for row in report["members"]} == set(extensions)
    assert all(row["report"] is not None for row in report["members"])
    findings = [
        row
        for row in report["findings"]
        if row["kind"] == "python_stable_abi_violation"
    ]
    (finding,) = findings
    assert finding["member"] == "second/_core.abi3.so"
    assert finding["observed_value"] == ["PyType_GetName (added 3.11)"]
    assert "abi3 floor 3.9" in finding["description"]

    policy = tmp_path / "policy.yml"
    policy.write_text("overrides: {python_stable_abi_violation: break}\n")
    gated = runner.invoke(
        main,
        [
            *args,
            "-o",
            "json=-",
            "--policy",
            str(policy),
            "--severity-preset",
            "strict",
        ],
    )
    assert gated.exit_code == 3, gated.output
    assert json.loads(gated.stdout)["exit_code"] == 3

    markdown = runner.invoke(main, [*args, "-o", "markdown=-"])
    assert markdown.exit_code == 0, markdown.output
    heading, detail = markdown.stdout.split("## Member `second/_core.abi3.so`")
    assert "PyType_GetName" not in heading
    assert "PyType_GetName (added 3.11)" in detail


@pytest.mark.parametrize("tag", ["cp311-abi3", "cp311-cp311"])
def test_audit_wheel_has_no_violation_when_the_floor_is_met_or_absent(
    tmp_path: Path, extensions: dict[str, Path], tag: str
) -> None:
    path = "second/_core.abi3.so"
    wheel = _wheel(tmp_path, tag, {path: extensions[path]})
    result = CliRunner().invoke(
        main, ["compare", "--no-baseline", str(wheel), "-o", "json=-"]
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert len(report["members"]) == 1
    assert not [
        row
        for row in report["findings"]
        if row["kind"] == "python_stable_abi_violation"
    ]


@pytest.mark.parametrize(
    ("tag", "requested", "effective"),
    [
        ("py312-none", "3.9", "3.9"),
        ("cp39-abi3", "3.12", "3.9"),
        ("cp312-abi3", "3.9", "3.9"),
    ],
)
def test_explicit_floor_is_checked_across_the_wheel(
    tmp_path: Path,
    extensions: dict[str, Path],
    tag: str,
    requested: str,
    effective: str,
) -> None:
    members = {
        key.replace(".abi3.so", ".cpython-312-x86_64-linux-gnu.so")
        if tag == "py312-none"
        else key: binary
        for key, binary in extensions.items()
    }
    wheel = _wheel(tmp_path, tag, members)
    args = ["compare", "--no-baseline", str(wheel), "--abi3-floor", requested]
    runner = CliRunner()
    result = runner.invoke(main, [*args, "-o", "json=-"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert {row["member"] for row in report["members"]} == set(members)
    violations = [
        row
        for row in report["findings"]
        if row["kind"] == "python_stable_abi_violation"
    ]
    (version_mismatch,) = [
        row
        for row in violations
        if row["observed_value"] == ["PyType_GetName (added 3.11)"]
    ]
    assert version_mismatch["member"].startswith("second/")
    assert f"abi3 floor {effective}" in version_mismatch["description"]
    expected_tags = set(members) if tag == "py312-none" else set()
    assert {
        row["member"] for row in violations if row["observed_value"] == ["cpython-312"]
    } == expected_tags

    preview = runner.invoke(main, [*args, "--dry-run"])
    assert preview.exit_code == 0, preview.output
    assert f"wheel audit floor: Python {effective}" in preview.stdout


@pytest.mark.parametrize("dry_run", [(), ("--dry-run",)])
def test_explicit_wheel_floor_still_validates_usage(
    tmp_path: Path, dry_run: tuple[str, ...]
) -> None:
    wheel = _wheel(tmp_path, "py312-none", {})
    runner = CliRunner()
    for operand, value, message in (
        (wheel, "3.xyz", "invalid --abi3-floor version"),
        (tmp_path, "3.12", "requires a wheel"),
    ):
        result = runner.invoke(
            main,
            ["compare", "--no-baseline", str(operand), "--abi3-floor", value, *dry_run],
        )
        assert result.exit_code == 64, result.output
        assert message in result.stderr


def test_audit_reports_unreadable_extension_alongside_readable_member(
    tmp_path: Path, extensions: dict[str, Path]
) -> None:
    clean = "first/_core.abi3.so"
    unreadable = tmp_path / "broken.pyd"
    unreadable.write_bytes(b"not a binary")
    wheel = _wheel(
        tmp_path,
        "cp39-abi3",
        {clean: extensions[clean], "other/broken.pyd": unreadable},
    )
    result = CliRunner().invoke(
        main, ["compare", "--no-baseline", str(wheel), "-o", "json=-"]
    )
    report = json.loads(result.stdout)
    members = {row["member"]: row for row in report["members"]}
    assert members[clean]["acquisition_state"] == "declared_absent"
    assert members["other/broken.pyd"]["acquisition_state"] == "failed"
    assert report["comparison_scope"]["completeness"] != "complete"
    assert result.exit_code == report["exit_code"] != 0


def test_abi3_violation_gates_under_exports_contract(
    tmp_path: Path, extensions: dict[str, Path]
) -> None:
    path = "second/_core.abi3.so"
    wheel = _wheel(tmp_path, "cp39-abi3", {path: extensions[path]})
    policy = tmp_path / "policy.yml"
    policy.write_text("overrides: {python_stable_abi_violation: break}\n")
    result = CliRunner().invoke(
        main,
        [
            "compare",
            "--no-baseline",
            str(wheel),
            "--contract",
            "exports",
            "--policy",
            str(policy),
            "--severity-preset",
            "strict",
            "-o",
            "json=-",
        ],
    )
    report = json.loads(result.stdout)
    (violation,) = [
        row
        for row in report["findings"]
        if row["kind"] == "python_stable_abi_violation"
    ]
    assert violation["member"] == path
    assert violation["observed_value"] == ["PyType_GetName (added 3.11)"]
    assert report["disposition_audit"]["counts"]["unresolved_relevance"] == 0
    assert report["exit_code"] == result.exit_code == 3
