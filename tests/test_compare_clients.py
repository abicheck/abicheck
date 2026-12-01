# SPDX-License-Identifier: Apache-2.0
import json
import os
import shutil
import subprocess
import sys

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
    spec = {"baseline": baseline.name, "config": config.name}
    matrix = tmp_path / "clients.yml"
    matrix.write_text(yaml.safe_dump({"first": spec, "second": spec}))
    trace = tmp_path / "events.jsonl"
    env["ABICHECK_MEMORY_TRACE"] = str(trace)
    result = subprocess.run(
        [*cli, "compare-clients", sdk, matrix, "--reports", tmp_path], env=env
    )
    assert result.returncode == 4
    for name in ("first", "second"):
        assert "BREAKING" in (tmp_path / f"{name}.md").read_text()
        assert json.loads((tmp_path / f"{name}.json").read_text())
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
