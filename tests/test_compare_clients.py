# SPDX-License-Identifier: Apache-2.0
import json
import os
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest
import yaml

from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
def test_two_clients_share_capture_and_both_report_a_break(tmp_path):
    if (
        sys.platform != "linux"
        or not shutil.which("g++")
        or not shutil.which("castxml")
    ):
        pytest.skip("requires Linux ELF, g++ and CastXML")
    env = dict(
        os.environ,
        XDG_CACHE_HOME=str(tmp_path / "cache"),
        ABICHECK_AST_FRONTEND="castxml",
    )
    cli = abicheck_command()
    sdk = tmp_path / "sdk"
    sdk.mkdir()
    config = tmp_path / "client.yml"
    config.write_text("release: {libraries: {libfoo.so: {headers: [api.hpp]}}}")
    baseline = tmp_path / "baseline.zip"
    for name in ("before", "after"):
        (sdk / "api.hpp").write_text(f'extern "C" int {name}();')
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", sdk / "libfoo.so"],
            text=True,
            input=f'extern "C" int {name}() {{ return 1; }}',
            check=True,
        )
        if name == "before":
            subprocess.run(
                [
                    *cli,
                    "dump",
                    sdk,
                    "--config",
                    config,
                    "--depth",
                    "headers",
                    "--bundle-facts-out",
                    baseline,
                ],
                check=True,
                env=env,
            )
    release = tmp_path / "release.zip"
    with ZipFile(release, "w") as archive:
        archive.write(baseline, "first.bundlefacts.zip")
        archive.write(baseline, "second.bundlefacts.zip")
    spec = {"baseline": release.name, "config": config.name}
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                name: {**spec, "baseline-member": f"{name}.bundlefacts.zip"}
                for name in ("first", "second")
            }
        )
    )
    trace = tmp_path / "events.jsonl"
    env["ABICHECK_MEMORY_TRACE"] = str(trace)
    summary = tmp_path / "step-summary.md"
    env["GITHUB_STEP_SUMMARY"] = str(summary)
    result = subprocess.run(
        [
            *cli,
            "compare-clients",
            sdk,
            matrix,
            "--reports",
            tmp_path,
            "--jobs",
            "2",
            "--job-memory-gib",
            "0.25",
        ],
        env=env,
    )
    assert result.returncode == 4
    for name in ("first", "second"):
        assert "BREAKING" in (tmp_path / f"{name}.md").read_text()
        data = json.loads((tmp_path / f"{name}.json").read_text())
        assert data["libraries"][0]["input_provenance"]["new"]["frontend"] == "castxml"
        assert f"| {name} | 1/1 | complete | BREAKING | 4" in summary.read_text()
    events = [json.loads(line)["event"] for line in trace.read_text().splitlines()]
    assert events.count("dump.cache.store:enter") == 1


def test_report_cannot_overwrite_another_clients_baseline(tmp_path):
    from click.testing import CliRunner

    from abicheck.frontends.cli.commands.compare_clients import compare_clients

    baseline = tmp_path / "first.json"
    baseline.write_text("baseline")
    matrix = tmp_path / "clients.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                name: {"baseline": baseline.name, "config": baseline.name}
                for name in ("first", "second")
            }
        )
    )
    result = CliRunner().invoke(
        compare_clients, [str(tmp_path), str(matrix), "--reports", str(tmp_path)]
    )
    assert result.exit_code == 2
    assert "overwrite an input" in result.output
    assert baseline.read_text() == "baseline"


def test_composite_action_forwards_job_value_as_one_argument(tmp_path):
    from pathlib import Path

    if not shutil.which("bash"):
        pytest.skip("requires bash")
    source = Path(__file__).resolve().parents[1] / "actions/compare-clients/action.yml"
    step = yaml.safe_load(source.read_text(encoding="utf-8"))["runs"]["steps"][0]["run"]
    root = tmp_path / "repo"
    (root / "action").mkdir(parents=True)
    (root / "action/install-abicheck.sh").write_text("exit 0\n")
    action = root / "actions/compare-clients"
    action.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    abicheck = bin_dir / "abicheck"
    abicheck.write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$CAPTURE"\n')
    abicheck.chmod(0o755)
    capture = tmp_path / "argv"
    hostile = "2; touch injected"
    env = dict(
        os.environ,
        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        GITHUB_ACTION_PATH=str(action),
        CAPTURE=str(capture),
        SDK="sdk",
        MATRIX="matrix.yml",
        REPORTS="reports",
        POLICY="",
        LABEL="",
        JOBS=hostile,
        JOB_MEMORY_GIB="6",
    )
    subprocess.run(["bash", "-ec", step], cwd=tmp_path, env=env, check=True)
    args = capture.read_text().splitlines()
    assert args[args.index("--jobs") + 1] == hostile
    assert not (tmp_path / "injected").exists()
