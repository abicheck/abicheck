# SPDX-License-Identifier: Apache-2.0
"""Fixed throwing overrides determine the source finding for added noexcept."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.noexcept_overrides import SYMBOL, Finality, header
from abiforge.run.single_factors import run
from formal.experiments.noexcept_overrides import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        not all(shutil.which(tool) for tool in ("clang++", "castxml", "nm")),
        reason="needs Clang, CastXML and binutils",
    ),
]


def _check(operands: tuple[Path | str, ...], root: Path, lost_override: bool) -> None:
    report = root / "report.json"
    result = run(
        abicheck_command("compare", *operands, "-o", f"json={report}"),
        root,
        check=False,
    )
    assert result.returncode == (2 if lost_override else 0), result.stderr
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["verdict"] == ("API_BREAK" if lost_override else "COMPATIBLE")
    expected = [("func_noexcept_added", SYMBOL)]
    if lost_override:
        expected.append(("func_virtual_noexcept_added", SYMBOL))
    assert sorted((c["kind"], c["symbol"]) for c in data["changes"]) == expected


def _live(old: Path, new: Path, backend: str) -> tuple[Path | str, ...]:
    return (
        old.with_name("libapi.so"),
        new.with_name("libapi.so"),
        "--header",
        f"old={old.with_name('api.hpp')}",
        "--header",
        f"new={new.with_name('api.hpp')}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        "compile.std=c++17",
    )


@pytest.mark.parametrize("backend", ("castxml", "clang"))
@pytest.mark.parametrize("finality", tuple(Finality))
def test_noexcept_added_reports_only_a_lost_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, finality: Finality
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    old, before = build(
        tmp_path / "old", (False, False), finality, "clang++", backend, "c++17"
    )
    new, after = build(
        tmp_path / "new", (True, True), finality, "clang++", backend, "c++17"
    )
    assert before is (finality is Finality.OPEN)
    assert after is False
    _check((old, new), tmp_path, before)
    _check(_live(old, new, backend), tmp_path, before)


def test_castxml_final_in_annotation_does_not_hide_lost_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    contents = header(Finality.OPEN, (False, False)).replace(
        "virtual int", '[[clang::annotate("x final y")]] virtual int'
    )
    old, before = build(
        tmp_path / "old",
        (False, False),
        Finality.OPEN,
        "clang++",
        "castxml",
        "c++17",
        contents=contents,
    )
    new, after = build(
        tmp_path / "new", (True, False), Finality.OPEN, "clang++", "castxml", "c++17"
    )
    assert before and not after
    _check((old, new), tmp_path, True)
    _check(_live(old, new, "castxml"), tmp_path, True)

    # Reproduce the erroneous method fact written by extractor generation 109.
    stale = load_snapshot(old)
    method = stale.function_map.get(SYMBOL)
    assert method is not None and method.is_final is False
    assert stale.fact_generations is not None
    stale.fact_generations = (109, *stale.fact_generations[1:])
    method.is_final = True
    legacy = tmp_path / "legacy.json"
    save_snapshot(stale, legacy)
    assert load_snapshot(legacy).fact_generations == stale.fact_generations
    _check((legacy, new), tmp_path, True)
