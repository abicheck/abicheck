# SPDX-License-Identifier: Apache-2.0
"""Which compiler options are ABI facts, and which ones a config may add."""

from __future__ import annotations

import itertools

import pytest

from abicheck._compiler_options import replays_into_parse
from abicheck.buildsource.adapters.adapter_shared import (
    derive_build_options,
    extract_abi_relevant_flags,
)
from abicheck.buildsource.build_config import load_build_config
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import BuildEvidence, CompileUnit
from abicheck.buildsource.build_query import inferred_query_command
from abicheck.buildsource.configure_args import configure_args_error


def _evidence(argv: list[str], standard: str = "") -> BuildEvidence:
    unit = CompileUnit(
        id="cu://x",
        source="x.cpp",
        language="CXX",
        standard=standard,
        argv=argv,
        abi_relevant_flags=extract_abi_relevant_flags(argv),
    )
    return BuildEvidence(
        compile_units=[unit], build_options=derive_build_options([unit])
    )


def _changed(old: list[str], new: list[str], *, cc: str, standard: str = "") -> set:
    a, b = (_evidence([cc, *f, "-c", "x.cpp"], standard) for f in (old, new))
    return {c.symbol.removeprefix("build-option:") for c in diff_build_evidence(a, b)}


#: Written from the MSVC documentation: option, its opposite, whether the first
#: is what ``cl`` does without any option.
MSVC_PAIRS = [
    ("MD", "MT", False),
    ("MT", "MTd", True),
    ("MD", "MDd", False),
    ("EHsc", "EHs-c-", False),
    ("GR", "GR-", True),
    ("Zc:wchar_t", "Zc:wchar_t-", True),
    ("Zc:threadSafeInit", "Zc:threadSafeInit-", True),
    ("Gd", "Gz", True),
    ("vmb", "vmg", True),
]


@pytest.mark.parametrize(("one", "other", "is_default"), MSVC_PAIRS)
def test_msvc_options(one, other, is_default):
    cl = r"C:\\VS\\bin\\cl.exe"

    assert _changed([f"/{one}"], [f"/{other}"], cc=cl)
    # cl takes either prefix, and CMake has written both.
    assert not _changed([f"/{one}"], [f"-{one}"], cc=cl)
    if is_default:
        assert not _changed([], [f"/{one}"], cc=cl)
        assert _changed([], [f"/{other}"], cc=cl)


@pytest.mark.parametrize("flag", ["-MD", "-MT", "-GR-", "/MD", "/J"])
def test_msvc_spellings_mean_nothing_to_gcc(flag):
    """``-MD`` writes a dependency file; ``/MD`` is a path."""
    assert not _changed([], [flag], cc="g++")


@pytest.mark.parametrize(
    ("feature", "since"),
    [("char8_t", 20), ("aligned-new", 17), ("sized-deallocation", 14)],
)
@pytest.mark.parametrize("year", [11, 14, 17, 20, 23])
def test_feature_default_follows_the_standard(feature, since, year):
    std = f"c++{year}"
    redundant, deviating = f"-f{feature}", f"-fno-{feature}"
    if year < since:
        redundant, deviating = deviating, redundant

    assert not _changed([], [redundant], cc="g++", standard=std)
    assert _changed([], [deviating], cc="g++", standard=std)


@pytest.mark.parametrize(
    ("feature", "since"),
    [("char8_t", 20), ("aligned-new", 17), ("sized-deallocation", 14)],
)
def test_a_switch_that_restores_the_old_default_is_no_change(feature, since):
    """``-std=c++11 -fsized-deallocation`` is what C++17 does by itself."""
    key = feature.replace("-", "_")
    years, flags = (11, 14, 17, 20, 23), ("", f"-f{feature}", f"-fno-{feature}")
    for old_year, new_year in itertools.product(years, repeat=2):
        for old_flag, new_flag in itertools.product(flags, repeat=2):
            sides = ((old_year, old_flag), (new_year, new_flag))
            on = [not f.startswith("-fno") if f else y >= since for y, f in sides]
            builds = [
                _evidence(["g++", *([f] if f else []), "-c", "x.cpp"], f"c++{y}")
                for y, f in sides
            ]
            found = {c.symbol for c in diff_build_evidence(*builds)}
            named = f"build-option:{key}" in found
            # A flag that says what its standard does anyway is the standard's doing.
            told = any(
                f and (y >= since) != (not f.startswith("-fno")) for y, f in sides
            )
            assert named == (on[0] != on[1] and told), sides


@pytest.mark.parametrize(
    ("a", "b"),
    [("-fsigned-char", "-fno-unsigned-char"), ("-funsigned-char", "-fno-signed-char")],
)
def test_two_spellings_of_one_char_mode(a, b):
    assert not _changed([a], [b], cc="g++")


@pytest.mark.parametrize("flag", ["-fabi-version=11", "-fabi-compat-version=11"])
def test_gcc_only_abi_revision_is_recorded_but_not_replayed(flag):
    """clang rejects the option, which failed the whole header parse."""
    assert _changed([], [flag], cc="g++")
    assert not replays_into_parse(flag)


# -- build.configure_args -----------------------------------------------------

ACCEPTED = {
    "cmake": ["-DBIG=ON", "-DX:STRING=a b;c", "-DCMAKE_BUILD_TYPE=Release"]
    + ["--preset=ci"],
    "meson": ["-Dbig=true", "-Dsub:opt=1", "--buildtype=release", "--cross-file=a.ini"],
    "bazel": ["--config=opt", "--define=big=1", "--copt=-O2", "--//pkg:flag=x"],
    "make": ["BIG=1", "CXXFLAGS=-O2 -g", "EMPTY="],
}
#: Each would choose what runs, where, or whether abicheck gets an answer.
REJECTED = {
    "cmake": ["--build", "-P", "-Pevil.cmake", "-B/elsewhere/x", "-S..", "-Cinit.cmake"]
    + ["-GNinja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=OFF", "--fresh", "target"],
    "meson": ["compile", "--reconfigure", "--wipe", "/elsewhere/x", "--native-file=-x"],
    "bazel": ["build", "//...", "--output=text", "--repo_env=X", "--"]
    + ["--output_base=/elsewhere/x"],
    "make": ["all", "-C/elsewhere", "-f", "MAKEFLAGS=", "MAKEFLAGS=-j", "X=$(shell id)"]
    + ["--eval=x", "MAKEFILES=evil.mk"],
}


@pytest.mark.parametrize(
    ("system", "arg"), [(s, a) for s in ACCEPTED for a in ACCEPTED[s]]
)
def test_accepted_configure_arg_reaches_the_command(system, arg, tmp_path):
    assert configure_args_error([arg], system) == ""
    assert configure_args_error([arg]) == ""
    command = inferred_query_command(system, tmp_path, configure_args=[arg])
    assert command is not None and arg in command


@pytest.mark.parametrize(
    ("system", "arg"), [(s, a) for s in REJECTED for a in REJECTED[s]]
)
def test_rejected_configure_arg(system, arg):
    assert configure_args_error([arg], system)


def test_config_with_a_bad_configure_arg_does_not_load(tmp_path):
    config = tmp_path / ".abicheck.yml"
    config.write_text("build:\n  configure_args: ['--build']\n")

    with pytest.raises(ValueError, match="build.configure_args.*--build"):
        load_build_config(config)
