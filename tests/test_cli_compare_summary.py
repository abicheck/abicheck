# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Pair summary parity through the native CLI, including nonzero outcomes."""

import json
from collections import Counter
from pathlib import Path

import pytest
from click.testing import CliRunner
from schema_validation import validate_instance

from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.schemas import current, load_compare_summary_schema
from abicheck.serialization import write_snapshot


def _pair(
    root: Path, removed: int = 0, *, api: bool = False, asymmetric: bool = False
) -> list[str]:
    paths = [root / "old build.abicheck.json.zst", root / "new build.json"]
    for i, path in enumerate(paths):
        params = [Param("x", "int", default="1" if api and i == 0 else None)]
        functions = [Function("keep", "_Z4keepi", "int", params=params)]
        if not i:
            for n in reversed(range(removed)):
                name = f"stable_{n:02}"
                functions.append(Function(name, name, "int"))
        binary_only = asymmetric and i == 1
        write_snapshot(
            AbiSnapshot(
                "libfoo.so",
                str(i + 1),
                functions=functions,
                from_headers=not binary_only,
                elf_only_mode=binary_only,
            ),
            path,
        )
    return [str(path) for path in paths]


def _compare(root: Path, pair: list[str], *args: str, code: int) -> dict:
    full = root / "full report.json"
    summary = root / "summary.json"
    result = CliRunner().invoke(
        main,
        [
            "compare",
            *pair,
            *args,
            "-o",
            f"json={full}",
            "-o",
            "summary-json=-",
            "-o",
            f"summary-json={summary}",
        ],
    )
    assert result.exit_code == code, result.output[-1200:]
    data = json.loads(result.stdout)
    assert data == json.loads(summary.read_text())
    validate_instance(data, load_compare_summary_schema())
    assert data["schema_version"] == current("compare-summary")
    report = json.loads(full.read_text())
    assert data["next_steps"] == report["next_steps"]
    assert data["compatibility_verdict"] == report["verdict"]
    assert data["severity_blocking"] == report.get("severity", {}).get("blocking")
    assert data["gate"] == {"passed": code == 0, "exit_code": report["exit"]["code"]}
    assert data["gate"]["exit_code"] == result.exit_code
    assert data["change_counts"] == Counter(row["kind"] for row in report["changes"])
    return data


@pytest.mark.parametrize(("preset", "code"), [("default", 4), ("info-only", 0)])
def test_same_removals_different_gates(tmp_path: Path, preset: str, code: int) -> None:
    data = _compare(
        tmp_path, _pair(tmp_path, 23), "--severity-preset", preset, code=code
    )
    assert data["compatibility_verdict"] == "BREAKING"
    assert data["severity_blocking"] is (preset == "default")
    assert data["next_steps"][0]["id"] == "verify_binary_consumers"
    assert data["func_removed"] == {
        "count": 23,
        "symbols": [f"stable_{n:02}" for n in range(20)],
        "truncated": True,
    }


def test_coverage_can_block_an_unchanged_pair(tmp_path: Path) -> None:
    pair = _pair(tmp_path)
    for args, code in [((), 0), (("--contract", "exports"), 1)]:
        data = _compare(tmp_path, pair, *args, code=code)
        assert data["compatibility_verdict"] == "NO_CHANGE"
        assert data["severity_blocking"] is None
        assert [step["id"] for step in data["next_steps"]] == (
            ["complete_contract"] if code else []
        )
        assert data["func_removed"] == {"count": 0, "symbols": [], "truncated": False}


def test_assurance_can_block_incomplete_evidence(tmp_path: Path) -> None:
    data = _compare(
        tmp_path,
        _pair(tmp_path, asymmetric=True),
        "--set",
        "assurance.require_complete=true",
        code=1,
    )
    assert [step["id"] for step in data["next_steps"]] == [
        "collect_types",
        "complete_analysis",
    ]


def test_api_break(tmp_path: Path) -> None:
    data = _compare(tmp_path, _pair(tmp_path, api=True), code=2)
    assert data["compatibility_verdict"] == "API_BREAK"
    assert data["next_steps"][0]["id"] == "verify_source_consumers"


def test_filtered_rows_do_not_narrow_gate(tmp_path: Path) -> None:
    data = _compare(
        tmp_path, _pair(tmp_path, 1), "--set", 'output.view=["show=variables"]', code=4
    )
    assert "func_removed" not in data["change_counts"]
    assert data["next_steps"][0]["id"] == "verify_binary_consumers"
    assert data["func_removed"]["count"] == 0


def test_reject_unsupported_or_missing_inputs(tmp_path: Path) -> None:
    old, new = _pair(tmp_path)
    for args in (
        ["--no-baseline", old],
        [str(tmp_path)] * 2,
        [old, new, "--dry-run"],
        [old, new + ".missing"],
    ):
        result = CliRunner().invoke(main, ["compare", *args, "-o", "summary-json=-"])
        assert result.exit_code == 64, result.output
        assert not result.stdout
        assert result.stderr


def test_command_discovery() -> None:
    runner = CliRunner()
    root = runner.invoke(main, ["--help"])
    assert root.exit_code == 0
    text = " ".join(root.stdout.split())  # the terminal's width sets the breaks
    assert "saved ABI snapshots" in text
    assert "declared release matrix" in text
    for flag in ("--help", "--help-all"):
        help_text = runner.invoke(main, ["compare", flag]).stdout
        intro = help_text.split("Exit codes", 1)[0]
        assert "--header old=" in intro and "--header new=" in intro
        assert "-o summary-json=-" in intro and "-o json=report.json" in intro
        assert "nonzero exit code" in intro


def test_unknown_input_has_no_summary(tmp_path: Path) -> None:
    old, new = _pair(tmp_path)
    Path(new).write_text("unknown format", encoding="utf-8")
    result = CliRunner().invoke(main, ["compare", old, new, "-o", "summary-json=-"])
    assert result.exit_code == 64
    assert not result.stdout
    assert "Cannot detect format" in result.stderr


def test_distinct_symbol_count_is_independent_of_row_count() -> None:
    from abicheck.report.compare_summary import render_compare_summary
    from abicheck.report.document import ReportDocument

    document = ReportDocument.from_mapping(
        {
            "verdict": "BREAKING",
            "exit": {"code": 4},
            "disposition_audit": {
                "counts": {"gating": 2},
                "detected_total": 2,
                "acknowledged_total": 0,
            },
            "changes": [{"kind": "func_removed", "symbol": "same_name"}] * 2,
        }
    )
    summary = json.loads(render_compare_summary(document))
    assert summary["change_counts"] == {"func_removed": 2}
    assert summary["func_removed"] == {
        "count": 1,
        "symbols": ["same_name"],
        "truncated": False,
    }


def test_next_steps_in_all_pair_views(tmp_path: Path) -> None:
    import shlex

    paths = {
        fmt: tmp_path / f"report.{fmt}"
        for fmt in ("json", "summary-json", "markdown", "html", "review")
    }
    args = ["compare", *_pair(tmp_path, 1), "-o", "terminal=-"]
    for fmt, path in paths.items():
        args.extend(["-o", f"{fmt}={path}"])
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 4
    views = {fmt: path.read_text(encoding="utf-8") for fmt, path in paths.items()}
    steps = json.loads(views["json"])["next_steps"]
    assert steps == json.loads(views["summary-json"])["next_steps"]
    assert len(steps) == 1
    for view in (result.stdout, views["review"], views["markdown"], views["html"]):
        assert steps[0]["message"] in view
        assert steps[0]["command"] in view
    retry = shlex.split(steps[0]["command"])
    assert retry[0] == "abicheck"
    assert retry[1:] == ["compare", "--help-topic", "used-by"]
    help_result = CliRunner().invoke(main, retry[1:])
    assert help_result.exit_code == 0 and "--used-by" in help_result.stdout
