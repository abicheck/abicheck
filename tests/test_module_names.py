# SPDX-License-Identifier: Apache-2.0
"""Report a renamed module independently of an importer's link requirements."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.module_names import initializer
from abiforge.run.single_factors import run
from formal.experiments.module_names import build, link_frozen
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def test_renamed_module_survives_saved_compare(tmp_path):
    # The witness needs Clang's omission of an unused module initializer,
    # which the distro Clang 18 still references in a passive importer.
    compiler = shutil.which("clang++-19") or "clang++"
    passive, passive_obs = build(tmp_path / "passive", (0, False, 0), "c++20", compiler)
    active, active_obs = build(tmp_path / "active", (0, True, 1), "c++20", compiler)
    renamed, new_obs = build(tmp_path / "renamed", (3, False, 3), "c++20", compiler)
    assert link_frozen(passive, renamed, passive_obs, new_obs, compiler)
    assert not link_frozen(active, renamed, active_obs, new_obs, compiler)
    assert link_frozen(active, passive, active_obs, passive_obs, compiler)

    def compare(old, new):
        path = tmp_path / "report.json"
        result = run(
            abicheck_command(
                "compare",
                old,
                new,
                "--depth",
                "headers",
                "--contract",
                "all",
                "-o",
                f"json={path}",
            ),
            tmp_path,
            check=False,
        )
        assert path.is_file(), result.stderr
        report = json.loads(path.read_text())
        return (
            result.returncode,
            report["verdict"],
            {
                (
                    c["kind"],
                    c["symbol"],
                    c["old_value"],
                    c["new_value"],
                    c.get("modulation_reason"),
                )
                for c in report["changes"]
                if c["kind"] not in {"exported_not_public", "public_not_exported"}
            },
        )

    old_name, new_name = "fixture.core", "sandbox.next"
    old_init, new_init = initializer(old_name), initializer(new_name)
    elf_changes = {
        ("func_removed_elf_only", old_init, old_init, None, None),
        ("func_added_elf_only", new_init, None, new_init, None),
    }
    source_change = (
        "func_removed",
        "entry",
        old_name,
        new_name,
        "declaration_removed_export_kept",
    )
    assert (
        compare(passive, renamed)
        == compare(active, renamed)
        == (4, "BREAKING", elf_changes | {source_change})
    )
    assert compare(active, passive) == (0, "NO_CHANGE", set())

    snap = load_snapshot(passive)
    assert snap.declarations.functions[0].module_export == (old_name, True)
    snap.declarations.functions[0].module_export = None
    legacy = tmp_path / "legacy.json"
    save_snapshot(snap, legacy)
    assert compare(legacy, renamed) == (4, "BREAKING", elf_changes)
