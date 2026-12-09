"""Cross-check the explicit GCC grammar and diagnostic override grids."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_cxx_dialects import profile_name
from abiforge.model.compiler_cxx_features import (
    conversion,
    conversion_cover,
    grammar,
    grammar_cover,
)
from abiforge.run.compiler_cxx_dialects import GCC_VERSION
from abiforge.run.compiler_cxx_features import replay_grammar, replay_permissive
from abiforge.run.single_factors import run


def test_complete_bounded_domains_and_distinct_feature_states():
    grammar_profiles = grammar_cover()
    conversion_profiles = conversion_cover()
    assert len(grammar_profiles) == 996 and len(set(grammar_profiles.values())) == 32
    assert (
        len(conversion_profiles) == 100 and len(set(conversion_profiles.values())) == 3
    )
    before = ("-fchar8_t", "-fno-operator-names", "-std=c++17")
    after = ("-std=c++17", "-fchar8_t", "-fno-operator-names")
    assert grammar_profiles[before] == grammar_profiles[after]
    assert grammar(before).char8 and not grammar(after).operator_names
    assert conversion(("-std=c++17", "-fpermissive", "-Werror", "-Wno-error")) == (
        0,
        "warning",
        "-fpermissive",
    )
    assert conversion(("-std=c++17", "-fno-permissive", "-Werror")) == (
        1,
        "error",
        "-fpermissive",
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_gcc_feature_schedules_reproduce_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "nm"
    ):
        pytest.skip("requires GNU nm on Linux x86-64")
    for candidate in ("g++-14", "g++"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    for replay, label, full_count, compact_count in (
        (replay_grammar, "grammar", 996, 32),
        (replay_permissive, "conversion", 100, 3),
    ):
        full = replay(tmp_path / label / "full", cc)
        compact = replay(tmp_path / label / "compact", cc, compact=True)
        assert full["certificate"] == compact["certificate"]
        assert len(full["rows"]) == full_count and len(compact["rows"]) == compact_count
        for name, rep in full["certificate"]["profile_to_representative"].items():
            assert (
                full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
            ), name

        if label == "grammar":
            assert full["certificate"]["minimum_abi_replacements"] == 2
            for name, rep in full["certificate"][
                "abi_profile_to_representative"
            ].items():
                assert (
                    full["rows"][name]["observation"]["abi"]
                    == compact["rows"][rep]["observation"]["abi"]
                ), name
            profile = (
                "-fchar8_t",
                "-fgnu-keywords",
                "-fno-operator-names",
                "-std=c++17",
            )
            observed = full["rows"][profile_name(profile)]["observation"]
            assert observed["macros"] == {
                "__cplusplus": "201703L",
                "__STRICT_ANSI__": "1",
                "__cpp_char8_t": "202207L",
            }
            assert observed["gnu_typeof_exit"] == observed["char8_t_exit"] == 0
            assert observed["operator_and_exit"] == 1
            assert observed["abi"]["exports"] == ["_Z13dialect_probeDu", "release_id"]
            assert (
                observed["abi"]["clients"]["_Z13dialect_probec"]["execution"]["exit"]
                == 127
            )
        else:
            enabled = profile_name(
                ("-std=c++20", "-fpermissive", "-Werror", "-Wno-error")
            )
            warned = full["rows"][enabled]["observation"]
            assert warned["abi"]["client_value"] == 43
            assert warned["abi"]["checker_findings"] == [
                ("FUNC_ADDED", "conversion_probe", "COMPATIBLE")
            ]
            promoted = profile_name(
                ("-std=c++20", "-fpermissive", "-Wno-error", "-Werror")
            )
            rejected = full["rows"][promoted]["observation"]
            assert rejected["diagnostics"] == [
                (
                    "error",
                    "invalid conversion from 'int' to 'int*'",
                    "-Werror=permissive",
                )
            ]
            assert rejected["exit"] == 1 and "abi" not in rejected
