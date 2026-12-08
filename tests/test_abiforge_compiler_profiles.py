"""Native compiler witnesses for the ordinary integration lane."""

from __future__ import annotations

import platform
from functools import partial
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any

import pytest

from abiforge.model import (
    compiler_array_warnings,
    compiler_c_dialects,
    compiler_enum_widths,
    compiler_flexible_arrays,
    compiler_format_warnings,
    compiler_packing,
    compiler_switch_warnings,
)
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run import (
    compiler_array_warnings as array_warnings,
    compiler_branch_hardening as branch_hardening,
    compiler_c_dialects as c_dialects,
    compiler_call_frames as call_frames,
    compiler_cet as cet,
    compiler_debug_formats as debug_formats,
    compiler_debug_levels as debug_levels,
    compiler_dwarf_indexes as dwarf_indexes,
    compiler_enum_widths as enum_widths,
    compiler_flexible_arrays as flexible_arrays,
    compiler_format_warnings as format_warnings,
    compiler_fp_evaluation as fp_evaluation,
    compiler_lto as lto,
    compiler_packing as packing,
    compiler_page_probes as page_probes,
    compiler_stack_canaries as stack_canaries,
    compiler_switch_warnings as switch_warnings,
)
from abiforge.run.single_factors import run
from tests._integration_platform import LINUX_ONLY

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = [pytest.mark.integration, LINUX_ONLY]


@pytest.fixture(scope="module")
def native_gcc14() -> str:
    tools = ("as", "ld.bfd", "nm", "objdump", "readelf")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            return cc
    pytest.skip(f"requires GCC {GCC_VERSION}")


def test_format_warning_profiles(tmp_path: Path, native_gcc14: str) -> None:
    refused = compiler_format_warnings.Profile(
        "c", "-O2", ("-Wformat=0", "-Werror=format-security")
    )
    enabled = compiler_format_warnings.Profile("c", "-O2", ("-Wformat=2",))
    suppressed = compiler_format_warnings.Profile(
        "c", "-O2", ("-Wformat=2", "-Wno-format-security")
    )
    rows = format_warnings.replay(
        tmp_path, native_gcc14, sample=(refused, enabled, suppressed)
    )["rows"]
    rejected = rows[refused.name]["observation"]
    assert rejected["compile_exit"] == 1
    assert rejected["diagnostics"][0]["option"] == "-Werror=format-security"
    warned = rows[enabled.name]["observation"]
    quiet = rows[suppressed.name]["observation"]
    assert "-Wformat-security" in {row.get("option") for row in warned["diagnostics"]}
    assert "-Wformat-security" not in {
        row.get("option") for row in quiet["diagnostics"]
    }
    assert warned["providers"] == quiet["providers"]
    assert warned["client"] == {"original": [24, 126], "swapped": [34, 126]}
    assert warned["checker"]["verdict"] == "BREAKING"


def test_array_warning_profiles(tmp_path: Path, native_gcc14: str) -> None:
    quiet, warned = (
        compiler_array_warnings.Profile("c", "-O2", (f"-Warray-bounds={level}",))
        for level in (0, 2)
    )
    rows = array_warnings.replay(tmp_path, native_gcc14, sample=(quiet, warned))["rows"]
    before, after = (rows[profile.name]["observation"] for profile in (quiet, warned))
    assert before["providers"] == after["providers"]
    assert all(
        item.get("option") != "-Warray-bounds="
        for item in before["probe"]["diagnostics"]
    )
    assert (
        sum(
            item.get("option") == "-Warray-bounds="
            for item in after["probe"]["diagnostics"]
        )
        == 2
    )


def test_c_dialect_profiles(tmp_path: Path, native_gcc14: str) -> None:
    c90 = compiler_c_dialects.Profile(("-std=c90",))
    c23 = compiler_c_dialects.Profile(("-std=c23",))
    override = compiler_c_dialects.Profile(("-std=c23", "--ansi"))
    rows = c_dialects.replay(tmp_path, native_gcc14, sample=(c90, c23, override))[
        "rows"
    ]
    assert rows[c90.name]["observation"] == rows[override.name]["observation"]
    assert rows[c90.name]["observation"]["checker"]["verdict"] == "BREAKING"
    assert rows[c23.name]["observation"]["checker"]["verdict"] == "NO_CHANGE"


def test_enum_width_profiles(tmp_path: Path, native_gcc14: str) -> None:
    default = compiler_enum_widths.Profile("c11", "-O2", ())
    short = compiler_enum_widths.Profile(
        "c11", "-O2", (compiler_enum_widths.ENUM, compiler_enum_widths.WCHAR)
    )
    rows = enum_widths.replay(tmp_path, native_gcc14, sample=(default, short))["rows"]
    assert rows[default.name]["observation"]["checker"]["verdict"] == "NO_CHANGE"
    reduced = rows[short.name]["observation"]
    assert reduced["provider"]["library"]["wchar"] == (2, 7)
    assert reduced["checker"]["verdict"] == "BREAKING"


def test_flexible_array_profiles(tmp_path: Path, native_gcc14: str) -> None:
    default, strict = (
        compiler_flexible_arrays.Profile("c", "-O2", (f"-fstrict-flex-arrays={level}",))
        for level in (0, 3)
    )
    rows = flexible_arrays.replay(tmp_path, native_gcc14, sample=(default, strict))[
        "rows"
    ]
    ordinary, flexible = (
        rows[profile.name]["observation"] for profile in (default, strict)
    )
    assert ordinary["client"]["original"][1:13:3] == [(1 << 64) - 1] * 4
    assert flexible["client"]["original"][1:13:3] == [0, 1, 4, (1 << 64) - 1]
    assert flexible["checker"]["verdict"] == "BREAKING"


def test_packing_profiles(tmp_path: Path, native_gcc14: str) -> None:
    default = compiler_packing.Profile("c", "-O2", ())
    packed = compiler_packing.Profile("c", "-O2", (f"{compiler_packing.PACK}=8",))
    rows = packing.replay(tmp_path, native_gcc14, sample=(default, packed))["rows"]
    assert rows[default.name]["observation"]["client"][:8] == [
        12,
        4,
        4,
        8,
        48,
        16,
        16,
        32,
    ]
    result = rows[packed.name]["observation"]
    assert result["client"][:8] == [12, 4, 4, 8, 32, 8, 8, 24]
    assert result["checker"]["verdict"] == "BREAKING"


def test_switch_warning_profiles(tmp_path: Path, native_gcc14: str) -> None:
    group, enum = (
        compiler_switch_warnings.Profile("c", "-O2", (flag,))
        for flag in ("-Wswitch", "-Wswitch-enum")
    )
    rows = switch_warnings.replay(tmp_path, native_gcc14, sample=(group, enum))["rows"]
    generic, enum_cases = (
        rows[profile.name]["observation"] for profile in (group, enum)
    )
    assert generic["providers"] == enum_cases["providers"]
    assert sum(item.get("option") == "-Wswitch" for item in generic["diagnostics"]) == 1
    assert (
        sum(item.get("option") == "-Wswitch-enum" for item in enum_cases["diagnostics"])
        == 3
    )


@pytest.mark.parametrize(
    "replay",
    [
        pytest.param(branch_hardening.replay, id="branch-hardening"),
        pytest.param(call_frames.replay, id="call-frames"),
        pytest.param(cet.replay, id="cet"),
        pytest.param(partial(cet.replay, lto=True), id="cet-lto"),
        pytest.param(debug_formats.replay, id="debug-formats"),
        pytest.param(debug_levels.replay, id="debug-levels"),
        pytest.param(dwarf_indexes.replay, id="dwarf-indexes"),
        pytest.param(fp_evaluation.replay, id="floating-point"),
        pytest.param(page_probes.replay, id="stack-probes"),
        pytest.param(stack_canaries.replay, id="stack-canaries"),
    ],
)
def test_compiler_artifact_representatives(
    tmp_path: Path, native_gcc14: str, replay: Callable[..., dict[str, Any]]
) -> None:
    result = replay(tmp_path, native_gcc14, artifacts_only=True)
    representatives = result["certificate"]["artifact_profile_to_representative"]
    assert set(result["rows"]) == set(representatives.values())
    assert 0 < len(result["rows"]) < len(representatives)


def test_lto_link_routes(tmp_path: Path, native_gcc14: str) -> None:
    result = lto.replay(tmp_path, native_gcc14, compact=True)
    assert len(result["rows"]) == 13
    assert result["control_client_exit"] == 44
    linked = [row["observation"]["linked"] for row in result["rows"].values()]
    assert {row["exit"] for row in linked} == {0, 1}
    assert {row["checker_verdict"] for row in linked if row["exit"] == 0} == {
        "NO_CHANGE"
    }
