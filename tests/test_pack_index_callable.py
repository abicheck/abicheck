"""Check binding of whole callable pointers selected by C++26 pack indexing."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.pack_index_callable import CONTROLS, PROFILES, compile_release, replay
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from tests._abicheck_subprocess import abicheck_command

pytestmark = pytest.mark.integration


def _standard(root: Path, backend: str) -> str:
    tools = ("clang++", "castxml") if backend == "castxml" else ("clang++",)
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Clang and the selected header frontend on Linux x86-64")
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("clang++ cannot select C++26")
    macros = run(
        ["clang++", f"-std={standard}", "-dM", "-E", "-x", "c++", "-"], root, ""
    ).stdout
    if "#define __cpp_pack_indexing " not in macros:
        pytest.skip("clang++ lacks C++26 pack indexing")
    return standard


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_pack_index_callable_schedule(tmp_path: Path, backend: str) -> None:
    _standard(tmp_path, backend)
    reference = replay(tmp_path, "clang++", backend)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert reference["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert compact["compact_rows"] == reference["compact_rows"]


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_pack_index_callable_reported_types_compile(
    tmp_path: Path, backend: str
) -> None:
    standard = _standard(tmp_path, backend)
    flag = f"-std={standard}"
    releases = [tmp_path / side for side in ("before", "after", "same")]
    saved = [release / "snapshot.json" for release in releases]
    for root, snapshot_path, (index, spelling) in zip(
        releases, saved, ((0, 0), (1, 0), (0, 1)), strict=True
    ):
        save_snapshot(
            compile_release(root, "clang++", flag, backend, index, spelling),
            snapshot_path,
        )

    expected_names = PROFILES.keys() | CONTROLS
    for other, alias_changed in ((1, True), (2, False)):
        original, replacement = releases[0], releases[other]
        live = [
            original / "libprobe.so",
            replacement / "libprobe.so",
            "-H",
            f"old={original / 'api.hpp'}",
            "-H",
            f"new={replacement / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            f"compile.std={standard}",
        ]
        for operands in (live, [saved[0], saved[other]]):
            report = tmp_path / "changes.json"
            result = subprocess.run(
                abicheck_command("compare", *operands, "-o", f"json={report}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == (4 if alias_changed else 0), result.stderr
            changes = {
                row["symbol"]: row
                for row in json.loads(report.read_text(encoding="utf-8"))["changes"]
                if row["kind"] == "typedef_base_changed"
                and row["symbol"] in expected_names
            }
            assert changes.keys() == (PROFILES.keys() if alias_changed else set())
            if alias_changed:
                for release, value in (
                    (original, "old_value"),
                    (replacement, "new_value"),
                ):
                    client = "\n".join(
                        [
                            '#include "api.hpp"',
                            *(
                                f"static_assert(__is_same(api::{name}, {row[value]}));"
                                for name, row in changes.items()
                            ),
                        ]
                    )
                    run(
                        [
                            "clang++",
                            flag,
                            "-pedantic-errors",
                            "-fsyntax-only",
                            "-x",
                            "c++",
                            "-",
                        ],
                        release,
                        client,
                    )
