from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_packing import NO_PACK, PACK, PROFILES, Profile
from abiforge.run.compiler_packing import replay
from abiforge.run.single_factors import run


def test_packing_model_distinguishes_the_global_switch_and_numeric_limit() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 1474
    profiles = set(PROFILES)
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            bare = Profile(language, optimization, (PACK,))
            numeric = Profile(language, optimization, (f"{PACK}=1",))
            restored = Profile(language, optimization, (f"{PACK}=2", PACK, NO_PACK))
            assert {bare, numeric, restored} <= profiles
            assert bare.forced
            assert not numeric.forced
            assert (
                bare.layouts()["Ordinary"]
                == numeric.layouts()["Ordinary"]
                == (6, 1, 1, 5)
            )
            assert bare.layouts()["LocalTwo"] == (6, 1, 1, 5)
            assert numeric.layouts()["LocalTwo"] == (8, 2, 2, 6)
            assert restored.layouts()["Ordinary"] == (8, 2, 2, 6)
            assert restored.layouts()["RestoredGlobal"] == (8, 2, 2, 6)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_packing_schedules_match_complete_reference(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    full = json.loads(json.dumps(replay(tmp_path / "reference grid", cc)))
    diagnostic = replay(tmp_path / "diagnostic schedule", cc, reference=full)
    artifact = replay(
        tmp_path / "artifact schedule", cc, reference=full, artifacts_only=True
    )
    cert = full["certificate"]
    assert len(full["rows"]) == 1474
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 128
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 31
    assert (
        sum(
            row["observation"]["compile_exits"]["provider"]
            for row in full["rows"].values()
        )
        == 92
    )
    for report, mapping, projection in (
        (diagnostic, "profile_to_representative", "observation"),
        (artifact, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == cert
        representatives = cert[mapping]
        assert set(representatives) == set(full["rows"])
        rebuilt = json.loads(json.dumps(report["rows"]))
        for name, row in full["rows"].items():
            assert row[projection] == rebuilt[representatives[name]][projection], name
        assert len(rebuilt) == len(
            {
                json.dumps(row[projection], sort_keys=True)
                for row in full["rows"].values()
            }
        )

    def observed(*options: str, language: str = "c") -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][Profile(language, "-O2", options).name][
            "observation"
        ]
        return result

    for language in ("c", "c++"):
        default = observed(language=language)
        bare = observed(PACK, language=language)
        numeric = observed(f"{PACK}=1", language=language)
        eight = observed(f"{PACK}=8", language=language)
        assert default["client"][:8] == [12, 4, 4, 8, 48, 16, 16, 32]
        assert bare["client"][:8] == numeric["client"][:8] == [6, 1, 1, 5, 18, 1, 1, 17]
        assert bare["client"][8:24] == [6, 1, 1, 5] * 4
        assert numeric["client"][8:24] == [
            8,
            2,
            2,
            6,
            6,
            1,
            1,
            5,
            8,
            2,
            2,
            6,
            6,
            1,
            1,
            5,
        ]
        assert default["client"][-1] == 89
        assert numeric["client"][-1] == 41
        assert eight["client"][:8] == [12, 4, 4, 8, 32, 8, 8, 24]
        assert eight["checker"]["verdict"] == "BREAKING"
        assert (
            observed(f"{PACK}=16", language=language)["checker"]["verdict"]
            == "NO_CHANGE"
        )
        restored = observed(f"{PACK}=2", PACK, NO_PACK, language=language)
        plain_two = observed(f"{PACK}=2", language=language)
        assert restored == plain_two
        forced_two = observed(PACK, f"{PACK}=2", language=language)
        assert forced_two["client"] == bare["client"]

    refused = observed(PACK, "-Werror=pragmas")
    assert refused["compile_exits"] == {"probe": 1, "provider": 1}
    assert refused["provider"] is refused["client"] is refused["checker"] is None
    assert (
        sum(
            event.get("option") == "-Werror=pragmas"
            for event in refused["provider_diagnostics"]["diagnostics"]
        )
        == 4
    )
    probe_only = observed("-Werror=unknown-pragmas")
    assert probe_only["compile_exits"] == {"probe": 1, "provider": 0}
    assert probe_only["client"] is not None
    bitfield = observed("-Werror=packed-bitfield-compat")
    assert bitfield["compile_exits"]["probe"] == 0
    assert any(
        event["kind"] == "note" and "offset of packed bit-field" in event["message"]
        for event in bitfield["probe"]["diagnostics"]
    )
    all_controls = full["controls"]["public_comparisons"]
    assert all_controls["pragma_under_bare_and_numeric_one"]["verdict"] == "BREAKING"
    assert all_controls["wide_alignment_at_eight"]["verdict"] == "BREAKING"
    assert all_controls["natural_layout_at_sixteen"]["verdict"] == "NO_CHANGE"
    assert all(
        result["exit"] == 1 for result in full["controls"]["out_of_range"].values()
    )
