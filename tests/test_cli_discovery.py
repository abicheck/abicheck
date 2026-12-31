# SPDX-License-Identifier: Apache-2.0
"""Discovery describes installed commands without running their workflows."""

import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model.tool_version import build_version


def _read(*args: str) -> str:
    result = CliRunner().invoke(main, list(args))
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    assert "\x1b" not in result.stdout
    return result.stdout


def test_catalog_matches_public_click_tree() -> None:
    raw = _read("--help-json")
    assert raw == _read("--help-json")
    root = json.loads(raw)
    assert root["schema_version"] == "abicheck.cli.v1"
    assert root["version"] == build_version()
    assert root["command"] == "abicheck"

    def check(node: dict, cmd: click.Command) -> None:
        assert [arg["name"] for arg in node["arguments"]] == [
            p.name for p in cmd.params if isinstance(p, click.Argument)
        ]
        options = [
            p
            for p in cmd.get_params(click.Context(cmd))
            if isinstance(p, click.Option) and not p.hidden
        ]
        assert {
            flag
            for o in node["options"].values()
            for flag in o["flags"] + o.get("secondary_flags", [])
        } == {flag for p in options for flag in p.opts + p.secondary_opts}
        if isinstance(cmd, click.Group):
            children = {k: v for k, v in cmd.commands.items() if not v.hidden}
            assert node["commands"].keys() == children.keys()
            for name, child in children.items():
                check(node["commands"][name], child)

    check(root, main)
    assert "--header" not in root["commands"]["deps"]["commands"]["compare"]["options"]


@pytest.mark.parametrize("name", ["compare", "dump"])
def test_topics_cover_every_public_analysis_option(name: str) -> None:
    data = json.loads(_read(name, "--help-json"))
    assert data["command"] == name
    assert (
        data["options"] == json.loads(_read("--help-json"))["commands"][name]["options"]
    )
    topics = data["topics"]
    assert set().union(*topics.values()) == {
        f for f in data["options"] if not f.startswith("--help")
    }
    catalog = _read(name, "--help-topic", "list")
    for topic, flags in topics.items():
        assert topic in catalog
        help_text = _read(name, "--help-topic", topic)
        assert all(flag in help_text for flag in flags)
        assert len(help_text.splitlines()) <= 40


def test_compare_capabilities() -> None:
    doc = json.loads(_read("compare", "--help-json"))
    assert doc["default_pair_exit_codes"]["4"].startswith("BREAKING")
    assert set(doc["default_pair_exit_codes"]) == {
        "0",
        "1",
        "2",
        "4",
        "5",
        "7",
        "16",
        "64",
    }
    assert doc["options"]["--policy"]["default"] == "strict_abi"
    assert [p["required"] for p in doc["arguments"]] == [True, False]
    options = doc["options"]
    assert options["--output"]["multiple"]
    assert options["--output"]["metavar"] == "FORMAT=DESTINATION"
    assert "summary-json" in options["--output"]["formats"]
    assert options["--severity-preset"]["choices"] == ["default", "strict", "info-only"]
    assert options["--depth"]["choices"] == ["binary", "headers", "build", "source"]
    assert options["--verbose"]["is_flag"]
    assert (
        "formats" not in json.loads(_read("dump", "--help-json"))["options"]["--output"]
    )


def test_focused_help() -> None:
    text = _read("compare", "--help-topic", "output")
    assert "-o summary-json=- -o json=report.json" in text
    assert "--header" not in text
    full = _read("compare", "--help-topic=--output")
    assert "--verbose" not in full and "per-component" in full
    assert "--include" not in _read("compare", "--help-topic", "header")
    assert "API_BREAK" in _read("compare", "--help-topic", "exit-codes")


@pytest.mark.parametrize("args", [["--help-topic", "headers"], ["--help-json"]])
def test_discovery_does_not_open_inputs_or_write_exports(
    tmp_path: Path, args: list[str]
) -> None:
    report = tmp_path / "report.json"
    _read("compare", "absent.so", "missing.so", "-o", f"json={report}", *args)
    assert not report.exists()


def test_unknown_topic_is_a_usage_error() -> None:
    result = CliRunner().invoke(main, ["dump", "--help-topic", "policy"])
    assert result.exit_code == 64
    assert not result.stdout
    assert "dump --help-topic list" in result.stderr
