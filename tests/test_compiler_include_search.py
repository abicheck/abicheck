"""Cross-check GCC path precedence, depfiles, providers and the compact grid."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_include_search import (
    AFTER,
    CONTEXTS,
    NORMAL,
    PROFILES,
    QUOTE,
    SYSTEM,
    SYSTEM_AS_USER,
    Selection,
    minimum_cover,
    select,
)
from abiforge.run.compiler_include_search import replay
from abiforge.run.compiler_option_coverage import advertised_spelling


def test_selection_keeps_order_within_a_search_class_and_suppresses_duplicates():
    angle, quote, local = CONTEXTS
    cover = minimum_cover()
    assert len(PROFILES) == len(cover) == 326
    assert len(set(cover.values())) == 10
    assert select((SYSTEM_AS_USER, NORMAL), angle) == Selection("system")
    assert select((NORMAL, SYSTEM_AS_USER), angle) == Selection("normal")
    assert select((SYSTEM_AS_USER, NORMAL, SYSTEM), angle) == Selection("normal")
    assert select((AFTER, SYSTEM_AS_USER, SYSTEM), angle) == Selection(
        "system", system=True
    )
    assert select((AFTER, SYSTEM, QUOTE, NORMAL), quote) == Selection("quote")
    assert select((AFTER, SYSTEM, QUOTE, NORMAL), local) == Selection("src")
    assert advertised_spelling(SYSTEM_AS_USER, {"-I": ["c++"]}) == "-I"


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_include_search_minimum_matches_every_observed_profile(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full, compact = (
        replay(tmp_path / "full"),
        replay(tmp_path / "compact", compact=True),
    )
    assert full["certificate"] == compact["certificate"]
    assert full["control_client_value"] == compact["control_client_value"] == 17
    rows = full["rows"]
    assert len(rows) == 326 and len(compact["rows"]) == 10
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert rows[name]["observation"] == compact["rows"][rep]["observation"], name

    ordinary = rows["Isystem"]["observation"]["angle"]
    promoted = rows["Isystem+isystem"]["observation"]["angle"]
    header = "system/abiforge_include_probe.hpp"
    assert ordinary["all_dependencies"] == promoted["all_dependencies"]
    assert (
        ordinary["abi"]
        == promoted["abi"]
        == {
            "exports": ["dep_probe", "header_system"],
            "client_value": 34,
            "checker_verdict": "COMPATIBLE",
            "checker_findings": [("FUNC_ADDED", "header_system", "COMPATIBLE")],
        }
    )
    assert (
        ordinary["user_dependencies"]["header_trace"]
        == promoted["user_dependencies"]["header_trace"]
        == header
    )
    assert ordinary["user_dependencies"]["prerequisites"] == [
        "src/provider.cpp",
        header,
    ]
    assert promoted["user_dependencies"]["prerequisites"] == ["src/provider.cpp"]

    missing = rows["iquote"]["observation"]["angle"]
    assert (
        missing["all_dependencies"]
        == missing["user_dependencies"]
        == {
            "exit": 1,
            "missing": "abiforge_include_probe.hpp",
        }
    )
    assert "abi" not in missing
    assert rows["iquote"]["observation"]["quote"]["abi"]["client_value"] == 32
    assert rows["iquote"]["observation"]["quote-local"]["abi"]["client_value"] == 31
