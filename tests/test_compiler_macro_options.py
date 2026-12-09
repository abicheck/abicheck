"""Preserve forced-header ordering, accepted builds and diagnostic rejections."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_macro_options import (
    DEFINE_ONE,
    DEFINE_TWO,
    FORCE_INCLUDE,
    MACRO_FILE,
    PROFILES,
    UNDEFINE,
    Outcome,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_macro_options import replay
from abiforge.run.compiler_option_coverage import advertised_spelling


def test_ordered_macro_domain_preserves_warnings_on_overridden_definitions():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == len(cover) == 652
    assert len(set(cover.values())) == 24
    assert Profile((DEFINE_ONE, UNDEFINE, DEFINE_TWO)).outcome() == Outcome(
        2, None, None
    )
    assert Profile((DEFINE_ONE, DEFINE_TWO, UNDEFINE)).outcome() == Outcome(
        0, None, "warning"
    )
    earlier_include = Profile(
        (FORCE_INCLUDE, MACRO_FILE, DEFINE_TWO, DEFINE_ONE), promote=True
    )
    assert earlier_include.outcome() == Outcome(4, 3, "error")
    assert cover[earlier_include].outcome() == earlier_include.outcome()


@pytest.mark.parametrize(
    ("flag", "spelling"),
    [
        (DEFINE_ONE, "-D<macro>[=<val>]"),
        (DEFINE_TWO, "-D<macro>[=<val>]"),
        (UNDEFINE, "-U<macro>"),
        ("-D", None),
        ("-UABI_LEVEL=2", None),
    ],
)
def test_inventory_maps_executed_macro_spellings(flag, spelling):
    options = {"-D<macro>[=<val>]": ["c++"], "-U<macro>": ["c++"]}
    assert advertised_spelling(flag, options) == spelling


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_macro_reference_and_independent_replay_preserve_abi(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full, compact = (
        replay(tmp_path / "full"),
        replay(tmp_path / "compact", compact=True),
    )
    assert full["certificate"] == compact["certificate"]
    assert (
        full["control"]
        == compact["control"]
        == {
            "exit": 0,
            "output": ["17", "1"],
            "missing_symbol": None,
        }
    )
    assert len(full["rows"]) == 652 and len(compact["rows"]) == 24
    assert full["certificate"]["outcomes_missing_from_single_flag_sweep"] == 19
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        )

    rows = full["rows"]
    ordinary = rows["DABI_LEVEL+DABI_LEVEL=2"]["observation"]
    rejected = rows["DABI_LEVEL+DABI_LEVEL=2+Werror"]["observation"]
    assert ordinary["diagnostics"] == [("warning", '"ABI_LEVEL" redefined', None)]
    assert ordinary["abi"]["execution"]["missing_symbol"] == "abi_variant_1"
    assert rejected["diagnostics"] == [("error", '"ABI_LEVEL" redefined', "-Werror")]
    assert rejected["build_exit"] == 1 and "abi" not in rejected
    assert ordinary["preprocessed_tokens"] == rejected["preprocessed_tokens"]

    forced = rows["include+imacros+DABI_LEVEL"]["observation"]["abi"]
    assert forced["exports"] == ["abi_included", "abi_variant_4", "release_id"]
    assert forced["execution"] == {
        "exit": 127,
        "output": ["43", "3"],
        "missing_symbol": "abi_variant_1",
    }
    assert forced["checker"]["verdict"] == "BREAKING"
    assert any(
        finding["symbol"] == "abi_variant_1" and finding["impact"] == "BREAKING"
        for finding in forced["checker"]["findings"]
    )
