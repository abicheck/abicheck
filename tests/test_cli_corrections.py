# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual retry through Click, including quoting and exit codes."""

import json
import shlex

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import AbiSnapshot
from abicheck.serialization import write_snapshot

_HINT = "Try (POSIX shell): "


@pytest.mark.parametrize(
    ("bad", "good"),
    [
        (["--format", "json"], ["-o", "json=-"]),
        (["--format=summary-json"], ["-o", "summary-json=-"]),
        (["--write", "json=-"], ["-o", "json=-"]),
        (["--json"], ["-o", "json=-"]),
        (["-o", "json"], ["-o", "json=-"]),
        (["--version", "old=1", "--json"], ["--label", "old=1", "-o", "json=-"]),
        (
            ["--old-header", "a b.h", "--new-header=c.h", "--json"],
            ["--header", "old=a b.h", "--header", "new=c.h", "-o", "json=-"],
        ),
    ],
)
def test_retry_is_executable(tmp_path, bad, good):
    runner = CliRunner()
    paths = [tmp_path / "old '$(echo a)'.json", tmp_path / "new build.json"]
    for i, path in enumerate(paths):
        write_snapshot(AbiSnapshot(library="demo", version=str(i)), path)
    args = ["compare", *map(str, paths)]
    error = runner.invoke(main, args + bad)
    assert error.exit_code == 64 and not error.stdout
    retry = shlex.split(error.stderr.split(_HINT)[1])
    assert retry[0] == "abicheck"
    assert retry[1:] == [*args, *good]
    result = runner.invoke(main, retry[1:])
    assert result.exit_code == 0, result.stderr
    assert json.loads(result.stdout)


@pytest.mark.parametrize("options", [[], ["--format", "json"]])
def test_retry_preserves_output_without_writing_it(tmp_path, options):
    report = tmp_path / "a b.json"
    args = ["compare", "old.so", "new.so"]
    error = CliRunner().invoke(main, [*args, *options, "-o", str(report)])
    assert error.exit_code == 64 and not report.exists()
    retry = shlex.split(error.stderr.split(_HINT)[1])
    assert retry[0] == "abicheck"
    assert retry[1:] == [*args, "-o", f"json={report}"]


@pytest.mark.parametrize(
    "args",
    [
        ["old", "--json"],
        ["old", "new", "--format", "unknown"],
        ["old", "new", "--format", "json", "-o", "markdown=-"],
        ["old", "new", "-o", "unknown.ext"],
        ["old", "new", "--json", "--set", "x=y"],
        ["old", "new", "--json", "-o", "json=-"],
        ["old", "new", "--json", "--unknown"],
        ["old.json", "new", "-o", "old.json"],
        ["old", "new", "--json", "--define", "VALUE=secret"],
        ["old\nname", "new", "--json"],
    ],
)
def test_no_misleading_retry(args):
    error = CliRunner().invoke(main, ["compare", *args])
    assert error.exit_code == 64 and _HINT not in error.stderr
