# SPDX-License-Identifier: Apache-2.0
"""The campaign summary merges only evidence for the selected wheel/profile."""

import json
import sys
from pathlib import Path

import pytest

from abiforge.run.pypi_constraint_summary import main


@pytest.mark.parametrize("include_retry", [False, True])
def test_constraint_summary_gates_on_exact_pair_and_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, include_retry: bool
) -> None:
    def write(name, *rows):
        path = tmp_path / name
        path.write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
        return str(path)

    old = {"filename": "wheel-1-py3-none-manylinux1_x86_64.whl", "sha256": "1" * 64}
    new = {"filename": "wheel-2-py3-none-manylinux1_x86_64.whl", "sha256": "2" * 64}
    pair = {
        "project": "wheel",
        "old": old,
        "new": new,
        "tags": ["py3-none-manylinux1_x86_64"],
        "status": "changed_headers",
        "changed_headers": [
            "include/base.h",
            "include/extra.h",
            "include/.clang-format",
        ],
    }
    no_headers = {
        **pair,
        "project": "lib",
        "status": "no_header_members",
        "changed_headers": [],
    }
    plan = write("plan.jsonl", pair, no_headers)

    def receipt(*, target="x86_64-unknown-linux-gnu", frontend="host", success=False):
        phase = "--offload-host-only" if frontend == "host" else "-fsycl-device-only"
        probe = {
            "status": "compiled",
            "argv": [
                "clang++",
                "-fsycl",
                phase,
                f"--target={target}",
                "-std=c++20",
                "-x",
                "c++",
                "input",
            ],
        }
        return {
            **pair,
            "probe_frontend": frontend,
            "probes": {
                "include/base.h": {"old": probe, "new": probe},
                "include/extra.h": {"old": probe, "new": probe},
            },
            "constraint_comparison": {
                "batches": [
                    {
                        "status": "reported",
                        "comparison_scope": "clang_constraint_tables",
                        "entries": ["include/base.h"],
                    },
                    {
                        "status": "reported" if success else "dump_failed",
                        "comparison_scope": "clang_constraint_tables",
                        "entries": ["include/extra.h"],
                        "dumps": {
                            "new": {"timed_out": True, "stderr_tail": "AST timeout"}
                        },
                    },
                ]
            },
        }

    baseline = write(
        "baseline.jsonl",
        receipt(),
        receipt(frontend="device", success=True),
        {**receipt(frontend="device", success=True), "probe_frontend": "host"},
        receipt(target="x86_64-pc-windows-msvc", success=True),
        {**receipt(success=True), "new": {**new, "sha256": "3" * 64}},
    )
    retry = write("retry.jsonl", receipt(success=True))
    out = tmp_path / "summary.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "summary",
            plan,
            "--out",
            str(out),
            "--platform",
            "manylinux1_x86_64",
            "--target",
            "x86_64-unknown-linux-gnu",
            "--frontend",
            "host",
            "--require-complete",
            "--receipt",
            baseline,
            *(["--receipt", retry] if include_retry else []),
        ],
    )

    assert main() == int(not include_retry)
    result, inventory = map(json.loads, out.read_text(encoding="utf-8").splitlines())
    assert inventory["status"] == "no_header_members"
    assert inventory["covered"] == 0
    assert result["required"] == 2
    assert result["non_cxx_include_entries"] == {
        "include/.clang-format": "format_configuration"
    }
    assert result["covered"] == (2 if include_retry else 1)
    assert result["status"] == ("complete" if include_retry else "partial")
    if include_retry:
        assert result["entries"]["include/extra.h"][0]["receipt"] == retry
    else:
        (attempt,) = result["pending"]["include/extra.h"]
        assert attempt["ast"]["steps"]["new"]["stderr_tail"] == "AST timeout"
