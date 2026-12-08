"""Independent reference and representative builds for Linux Clang L2."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any

import pytest

from abiforge.model.clang_layout_options import (
    ENUM,
    NO_ENUM,
    NO_PACK,
    PACK,
    PROFILES,
    SUPPRESS_UNUSED,
    WCHAR,
    Profile,
)
from abiforge.run.clang_layout_options import replay

if TYPE_CHECKING:
    from collections.abc import Mapping


def _name(*options: str, standard: str = "c11", optimization: str = "-O2") -> str:
    return "+".join((f"-std={standard}", optimization, *options))


def test_clang_layout_model_keeps_order_and_pragma_interactions() -> None:
    assert len(PROFILES) == len({profile.name for profile in PROFILES}) == 1320
    for standard in ("c11", "c++17"):
        numeric = Profile(standard, "-O2", (f"{PACK}=2", NO_PACK))
        reversed_options = Profile(standard, "-O2", (NO_PACK, f"{PACK}=2"))
        forced = Profile(standard, "-O2", (f"{PACK}=2", NO_PACK, "-Werror"))
        assert {numeric, reversed_options, forced} <= set(PROFILES)
        assert numeric.layouts() == reversed_options.layouts()
        assert not numeric.refuses and forced.refuses
        assert numeric.layouts()["PragmaOne"] == (5, 1, 0, 1)
        assert numeric.layouts()["PragmaRestored"] == (6, 2, 0, 2)
        bare = Profile(standard, "-O2", (PACK,))
        assert bare.layouts()["PragmaTwo"] == (6, 2, 0, 2)
        assert bare.layouts()["PragmaDefault"] == (5, 1, 0, 1)


def _projection(observation: Any) -> str:
    return json.dumps(observation, sort_keys=True)


def _verify_schedule(
    full: Mapping[str, Any], reduced: Mapping[str, Any], mapping: str, projection: str
) -> None:
    certificate = full["certificate"]
    assert reduced["certificate"] == certificate
    assert reduced["controls"] == full["controls"]
    representatives = certificate[mapping]
    assert set(representatives) == set(full["rows"])
    assert set(reduced["rows"]) == set(representatives.values())
    assert len(reduced["rows"]) == len(
        {_projection(row[projection]) for row in full["rows"].values()}
    )
    for name, row in full["rows"].items():
        assert _projection(row[projection]) == _projection(
            reduced["rows"][representatives[name]][projection]
        ), name


@pytest.fixture
def clang19() -> str:
    compiler = which("clang-19")
    if (
        (platform.system(), platform.machine()) != ("Linux", "x86_64")
        or compiler is None
        or not all(which(tool) for tool in ("nm", "strip"))
    ):
        pytest.skip("requires Linux x86-64, clang-19 and GNU binutils")
    return compiler


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.timeout(1200)
def test_clang_l2_independent_schedules_preserve_complete_reference(
    tmp_path: Path,
    clang19: str,
) -> None:

    def run_schedule(mode: str, *options: str) -> dict[str, Any]:
        receipt = tmp_path / f"{mode}.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abiforge.run.clang_layout_options",
                str(receipt),
                "--cc",
                clang19,
                *options,
            ],
            check=True,
            env={**os.environ, "XDG_CACHE_HOME": str(tmp_path / f"{mode}-cache")},
            timeout=1150,
        )
        result: dict[str, Any] = json.loads(receipt.read_text(encoding="utf-8"))
        return result

    reference = tmp_path / "reference.json"
    full = run_schedule("reference")
    compact = run_schedule("compact", "--reference", str(reference))
    artifacts = run_schedule("artifacts", "--reference", str(reference), "--artifacts")

    assert len(full["rows"]) == 1320
    assert len(artifacts["rows"]) < len(compact["rows"]) < len(full["rows"])
    _verify_schedule(full, compact, "profile_to_representative", "observation")
    _verify_schedule(
        full, artifacts, "artifact_profile_to_representative", "artifact_observation"
    )
    assert len(compact["rows"]) == full["certificate"]["minimum_replacements"]
    assert (
        len(artifacts["rows"]) == full["certificate"]["minimum_artifact_replacements"]
    )
    _assert_layout_observations(full["rows"])


@pytest.mark.integration
def test_clang_l2_representative_profiles(tmp_path: Path, clang19: str) -> None:
    options = (
        (),
        (f"{PACK}=2",),
        (NO_PACK, f"{PACK}=2"),
        (f"{PACK}=2", NO_PACK),
        (f"{PACK}=2", NO_PACK, "-Werror"),
        (f"{PACK}=2", NO_PACK, "-Werror", SUPPRESS_UNUSED),
        (f"{PACK}=invalid",),
        (ENUM, NO_ENUM),
        (f"{PACK}=16",),
        (f"{PACK}=2", ENUM, WCHAR),
    )
    report = replay(
        tmp_path,
        clang19,
        sample=tuple(
            Profile(standard, "-O2", flags)
            for standard in ("c11", "c++17")
            for flags in options
        ),
    )
    _assert_layout_observations(report["rows"])


def _assert_layout_observations(rows: Mapping[str, Any]) -> None:
    def observed(*options: str, standard: str = "c11") -> dict[str, Any]:
        return rows[_name(*options, standard=standard)]["observation"]

    for standard in ("c11", "c++17"):
        default = observed(standard=standard)
        packed = observed(f"{PACK}=2", standard=standard)
        first = observed(NO_PACK, f"{PACK}=2", standard=standard)
        last = observed(f"{PACK}=2", NO_PACK, standard=standard)
        assert first == last
        assert first["provider"] == packed["provider"]
        assert "argument unused during compilation" in first["diagnostics"][0]
        assert (
            observed(f"{PACK}=2", NO_PACK, "-Werror", standard=standard)["compile_exit"]
            == 1
        )
        assert (
            observed(
                f"{PACK}=2", NO_PACK, "-Werror", SUPPRESS_UNUSED, standard=standard
            )
            == packed
        )
        assert observed(f"{PACK}=invalid", standard=standard)["provider"] is None
        assert observed(ENUM, NO_ENUM, standard=standard) == default
        assert observed(f"{PACK}=16", standard=standard) == default

        joint = observed(f"{PACK}=2", ENUM, WCHAR, standard=standard)["provider"]
        assert joint["frozen_client"][-4:] == [1, 2, 0x2345, 41]
        assert joint["llvm_calls"]["packet_echo"]["byval"] is True
        assert joint["llvm_calls"]["packet_echo"]["sret"] is True
        assert joint["llvm_calls"]["enum_echo"]["return"] == "i8"
        assert joint["llvm_calls"]["wchar_echo"]["return"] == "i16"
        assert joint["l2_default_flags"] == {"verdict": "NO_CHANGE", "findings": []}
        assert joint["l2_matched_flags"]["verdict"] == "BREAKING"
        assert {item["kind"] for item in joint["l2_matched_flags"]["findings"]} >= {
            "ENUM_UNDERLYING_SIZE_CHANGED",
            "STRUCT_RETURN_CONVENTION_CHANGED",
            "TYPE_FIELD_OFFSET_CHANGED",
        }
