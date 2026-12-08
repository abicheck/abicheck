from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_flexible_arrays import PROFILES, TAILS, Profile
from abiforge.run.compiler_flexible_arrays import replay
from abiforge.run.single_factors import run


def test_flexible_array_domain_includes_orders_and_local_overrides() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 1076
    assert len(TAILS) == len(set(TAILS)) == 16
    profiles = set(PROFILES)
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            for level in range(4):
                assert (
                    Profile(language, optimization, (f"-fstrict-flex-arrays={level}",))
                    in profiles
                )
        negative, positive = "-fno-strict-flex-arrays", "-fstrict-flex-arrays"
        disabled = Profile(language, "-O2", (positive, negative))
        enabled = Profile(language, "-O2", (negative, positive))
        assert {disabled, enabled} <= profiles
        assert disabled.level == 0
        assert enabled.level == 3


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_flexible_array_schedules_match_complete_reference(tmp_path: Path) -> None:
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
    assert len(full["rows"]) == 1076
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 42
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 15
    assert (
        sum(
            row["observation"]["compile_exits"]["provider"]
            for row in full["rows"].values()
        )
        == 8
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

    def observed(
        *options: str, language: str = "c", optimization: str = "-O2"
    ) -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][
            Profile(language, optimization, options).name
        ]["observation"]
        return result

    unknown = (1 << 64) - 1
    matrix = [
        [unknown, unknown, unknown, unknown],
        [unknown, unknown, 4, unknown],
        [unknown, 1, 4, unknown],
        [0, 1, 4, unknown],
    ]
    client_layout = [(4, 4), (8, 4), (8, 4), (4, 4)]
    control_bounds = [
        unknown,
        unknown,
        unknown,
        0,
        unknown,
        unknown,
        1,
        1,
        unknown,
        4,
        4,
        4,
    ]
    for level, expected in enumerate(matrix):
        option = f"-fstrict-flex-arrays={level}"
        row = observed(option)
        data = row["client"]["original"]
        assert data[1:13:3] == expected
        assert data[13::3] == control_bounds
        assert list(zip(data[2:13:3], data[3:13:3], strict=True)) == client_layout
        assert row["client"]["swapped"] == [34, *data[1:]]
        assert (
            observed(option, optimization="-O0")["client"]["original"][1::3]
            == [unknown] * 16
        )
        assert (
            observed(option, language="c++")["client"]["original"][1::3]
            == [unknown] * 16
        )
        assert row["checker"]["verdict"] == "BREAKING"
        assert [entry[0] for entry in row["checker"]["findings"]].count(
            "TYPE_FIELD_OFFSET_CHANGED"
        ) == 2

    nested = observed("-Wflex-array-member-not-at-end")
    assert nested["compile_exits"]["nested_probe"] == 0
    assert any(
        event.get("option") == "-Wflex-array-member-not-at-end"
        for event in nested["nested_probe"]["diagnostics"]
    )
    promoted = observed("-Werror=flex-array-member-not-at-end")
    assert promoted["compile_exits"] == {
        "bound_probe": 0,
        "nested_probe": 1,
        "provider": 0,
    }
    assert promoted["probe_objects"]["nested"] is None
    assert promoted["client"] == nested["client"]
    cpp = observed("-Wno-flex-array-member-not-at-end", language="c++")
    assert cpp["compile_exits"]["nested_probe"] == 1
    assert cpp["compile_exits"]["provider"] == 0
    assert cpp["client"] is not None
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            for alias, level in (
                ("-fstrict-flex-arrays", 3),
                ("-fno-strict-flex-arrays", 0),
            ):
                assert observed(
                    alias, language=language, optimization=optimization
                ) == observed(
                    f"-fstrict-flex-arrays={level}",
                    language=language,
                    optimization=optimization,
                )

    controls = full["controls"]
    assert controls["default_client"] != controls["strict_client"]
    assert (
        controls["public_comparisons"]["same_layout_changed_policy"]["verdict"]
        == "NO_CHANGE"
    )
    assert controls["public_comparisons"]["reordered_layout"]["verdict"] == "BREAKING"
    assert controls["invalid_level"]["exit"] == 1
