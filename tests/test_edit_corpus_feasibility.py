# SPDX-License-Identifier: Apache-2.0
"""Which library and consumer pairs of the edit corpus can work at all.

A pair whose consumer cannot link or run against the *old* library says nothing
about an edit. The integration tests here build such pairs, so each rule that
excludes one is checked against the compilers, not against itself.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from abiforge.checkers.operation_mapping import unexplained_failures
from abiforge.model.api_basis import FAMILIES as API_FAMILIES
from abiforge.model.config import (
    NEEDS,
    STANDARD_BY_NAME as STD,
    Consumer,
    Flags,
    Toolchain,
    default_config,
    unmet,
)
from abiforge.model.seeds import SEED_BY_NAME
from abiforge.model.space import consumer_conflict
from abiforge.operators import OP_BY_NAME
from abiforge.run.exec import CompileError, build_consumers
from abiforge.run.harness import build_library
from abiforge.run.toolchains import (
    build_toolchains,
    containers_unreadable,
    elf_link_unavailable,
    execution_unavailable,
    unavailable,
)

GCC = Toolchain("gcc", 13, "gcc", "g++")
CLANG = Toolchain("clang", 18, "clang", "clang++")


def _pair(seed: str, flags: Flags, theirs: Flags, tc=GCC, user=GCC, std="", ustd=""):
    lang = SEED_BY_NAME[seed].lang
    std = std or ("c++23" if lang == "c++" else "c17")
    config = default_config(lang, tc).with_(
        std=STD[std],
        flags=flags,
        evidence="binary",
        consumers=(Consumer(toolchain=user, std=STD[ustd or std], flags=theirs),),
    )
    return config, config.consumer_set[0]


@pytest.mark.parametrize("packed_side", ["both", "library", "consumer"])
@pytest.mark.parametrize("seed", ["c_common", "cxx_common", "c_core"])
def test_packed_enums_of_two_sizes_are_not_one_layout(
    seed: str, packed_side: str
) -> None:
    ours = Flags(pack=None if packed_side == "consumer" else 1)
    theirs = Flags(pack=None if packed_side == "library" else 1, short_enums=True)
    config, consumer = _pair(seed, ours, theirs)
    assert "enum" in (consumer_conflict(SEED_BY_NAME[seed], config, consumer) or "")
    # Padding absorbs the same difference, and equal enums need none.
    for a, b in (
        (Flags(), Flags(short_enums=True)),
        (Flags(pack=1), Flags(pack=1)),
        (Flags(pack=1, short_enums=True), Flags(pack=1, short_enums=True)),
    ):
        config, consumer = _pair(seed, a, b)
        assert consumer_conflict(SEED_BY_NAME[seed], config, consumer) is None


def test_a_library_without_an_enum_keeps_its_layout_under_short_enums() -> None:
    config, consumer = _pair("c_opaque", Flags(pack=1), Flags(pack=1, short_enums=True))
    assert consumer_conflict(SEED_BY_NAME["c_opaque"], config, consumer) is None


@pytest.mark.parametrize(
    ("bits", "tc", "user", "ustd", "seed", "refused"),
    [
        (32, GCC, CLANG, "c++23", "cxx_language", True),
        (32, CLANG, GCC, "c++20", "cxx_language", True),
        (64, GCC, CLANG, "c++23", "cxx_language", False),
        (32, GCC, GCC, "c++23", "cxx_language", False),
        # Before C++20 the consumer has no coroutine to hand over.
        (32, GCC, CLANG, "c++17", "cxx_language", False),
        (32, GCC, CLANG, "c++23", "cxx_common", False),
    ],
)
def test_a_coroutine_frame_crosses_compilers_on_64_bits_only(
    bits, tc, user, ustd, seed, refused
) -> None:
    flags = Flags(bits=bits)
    config, consumer = _pair(seed, flags, flags, tc, user, ustd=ustd)
    why = consumer_conflict(SEED_BY_NAME[seed], config, consumer)
    assert (why is not None) is refused


def test_every_need_names_a_condition_some_flag_removes() -> None:
    flags = [Flags(pack=1), Flags(short_enums=True), Flags(bits=32)]
    for need in NEEDS:
        assert unmet((need,), Flags()) is None
        assert any(unmet((need,), f) for f in flags), need
    stated = {n for f in API_FAMILIES for e in f.edits for n in e.needs}
    assert stated <= NEEDS.keys()


def test_an_operator_is_refused_where_its_outcome_has_no_ground() -> None:
    base = default_config("c++", GCC)
    for name, flags in (
        ("used_member_aligned", Flags(pack=1)),
        ("used_member_widened", Flags(bits=32)),
        ("dispatched_plain_enum_became_scoped", Flags(short_enums=True)),
    ):
        op = OP_BY_NAME[name]
        assert op.requires(base) is None
        assert op.requires(base.with_(flags=flags)) is not None


def test_a_rebound_symbol_fails_past_the_loader() -> None:
    run = ["run c_common [x]: output labels=23 -> labels=32"]
    missing = ["run c_common [x]: exit 0 -> 127 (undefined symbol: f)"]
    assert not unexplained_failures(["SYMBOL_REBOUND"], run)
    assert not unexplained_failures(["SYMBOL_REBOUND"], missing)
    # A removed name is the loader's to report: another output needs a cause.
    assert unexplained_failures(["FUNC_REMOVED"], run) == run
    assert not unexplained_failures(["FUNC_REMOVED"], missing)


def _installed(family: str) -> Toolchain:
    of = [t for t in build_toolchains() if t.family == family]
    if not of:
        pytest.skip(f"no {family} installed")
    return of[-1]


def _runs(tmp_path: Path, seed: str, config, consumer) -> bool:
    """Whether the consumer builds and runs against the library it was built for."""
    if why := (
        unavailable(config)
        or elf_link_unavailable(SEED_BY_NAME[seed], config)
        or execution_unavailable(config)
    ):
        pytest.skip(why)
    lib = build_library(SEED_BY_NAME[seed], config, tmp_path / "lib")
    try:
        build_consumers(
            SEED_BY_NAME[seed], consumer, lib, tmp_path / "use", config.std.year
        )
    except (CompileError, AssertionError):
        return False
    return True


@pytest.mark.integration
@pytest.mark.parametrize("family", ["gcc", "clang"])
@pytest.mark.parametrize(
    ("seed", "std"),
    [
        ("cxx_common", "c++17"),
        ("cxx_api_names", "c++17"),
        ("c_common", "c17"),
        ("c_versions", "c17"),
    ],
)
def test_a_hidden_library_exports_what_its_header_declares(
    tmp_path: Path, seed: str, std: str, family: str
) -> None:
    tc = _installed(family)
    flags = Flags(opt="O2", visibility="hidden")
    assert _runs(tmp_path, seed, *_pair(seed, flags, flags, tc, tc, std))


@pytest.mark.integration
def test_a_library_without_an_enum_runs_with_short_enums(tmp_path: Path) -> None:
    gcc = _installed("gcc")
    pair = _pair("c_opaque", Flags(pack=1), Flags(pack=1, short_enums=True), gcc, gcc)
    assert _runs(tmp_path, "c_opaque", *pair)


@pytest.mark.integration
@pytest.mark.parametrize("family", ["gcc", "clang"])
@pytest.mark.parametrize("seed", [f.seed for f in API_FAMILIES if f.lang == "c++"])
def test_a_client_newer_than_its_library_uses_what_the_library_has(
    tmp_path: Path, seed: str, family: str
) -> None:
    tc = _installed(family)
    pair = _pair(seed, Flags(), Flags(), tc, tc, "c++11", "c++20")
    assert _runs(tmp_path, seed, *pair)


@pytest.mark.integration
def test_the_excluded_pairs_really_fail_against_their_own_library(
    tmp_path: Path,
) -> None:
    gcc = _installed("gcc")
    enums = _pair("c_common", Flags(pack=1), Flags(pack=1, short_enums=True), gcc, gcc)
    assert consumer_conflict(SEED_BY_NAME["c_common"], *enums)
    assert not _runs(tmp_path / "enums", "c_common", *enums)
    packed = _pair("cxx_common_body", Flags(pack=1), Flags(pack=1), gcc, gcc, "c++17")
    assert not _runs(tmp_path / "nodes", "cxx_common_body", *packed)


@pytest.mark.integration
@pytest.mark.parametrize("std", ["c++17", "c++20", "c++23"])
def test_containers_are_called_unreadable_only_where_the_compiler_says_so(
    tmp_path: Path, std: str
) -> None:
    source = tmp_path / "use.cpp"
    source.write_text(
        "#include <map>\nint f() { std::map<int, int> m; return m[1]; }\n"
    )
    compared = 0
    for tc in build_toolchains():
        why = containers_unreadable(SEED_BY_NAME["cxx_common_body"], tc, STD[std])
        config = default_config("c++", tc).with_(std=STD[std])
        if unavailable(config):
            continue
        done = subprocess.run(
            [tc.cxx, f"-std={STD[std].spellings[-1]}", "-fsyntax-only", str(source)],
            capture_output=True,
            check=False,
        )
        compared += 1
        assert (why is not None) is (done.returncode != 0), tc.id
        assert containers_unreadable(SEED_BY_NAME["c_core"], tc, STD[std]) is None
    if not compared:
        pytest.skip(f"no compiler with {std} installed")
