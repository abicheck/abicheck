# SPDX-License-Identifier: Apache-2.0
"""Compiler and saved-snapshot witnesses for class-template friend access."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.friend_template_grants import friend_template_removals
from abicheck.model.entities import RecordType
from abiforge.model.friend_template_grants import friend_template_grant_edit
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
def test_class_template_friend_removal_survives_snapshot_compare(
    tmp_path: Path,
) -> None:
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")
    edit = friend_template_grant_edit()
    snapshots = []
    for side, source in (("old", edit.before), ("new", edit.after)):
        header = tmp_path / f"{side}.hpp"
        header.write_text(source, encoding="utf-8")
        client = subprocess.run(
            [
                clang,
                "-std=c++20",
                "-fsyntax-only",
                "-include",
                str(header),
                "-x",
                "c++",
                "-",
            ],
            input=edit.client,
            text=True,
            capture_output=True,
            timeout=30,
        )
        if side == "old":
            assert client.returncode == 0, client.stderr
        else:
            assert client.returncode != 0 and "is a private member" in client.stderr
        snapshot = tmp_path / f"{side}.json"
        subprocess.run(
            abicheck_command(
                "dump",
                "--depth",
                "headers",
                "-H",
                header,
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++20",
                "-o",
                snapshot,
            ),
            check=True,
            timeout=60,
        )
        snapshots.append(snapshot)

    report = tmp_path / "compare.json"
    subprocess.run(
        abicheck_command("compare", *snapshots, "-o", f"json={report}"), timeout=60
    )
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["verdict"] == "API_BREAK"
    findings = payload["changes"]
    assert len(findings) == 1
    assert findings[0]["kind"] == "class_template_friend_removed"
    assert findings[0]["symbol"].startswith("api::Node<")
    assert findings[0]["old_value"] == "api::detail::Access"


def test_friend_removal_requires_two_observations():
    before = RecordType("Owner", "class", cxx_friend_templates=("api::Access",))
    legacy = RecordType("Owner", "class")
    empty = RecordType("Owner", "class", cxx_friend_templates=())
    assert friend_template_removals(before, legacy) == []
    assert friend_template_removals(legacy, empty) == []
    assert friend_template_removals(empty, before) == []
    assert [change.old_value for change in friend_template_removals(before, empty)] == [
        "api::Access"
    ]
