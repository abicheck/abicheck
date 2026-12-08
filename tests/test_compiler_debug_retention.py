"""Verify GCC debug retention schedules and the class layout witness."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_retention import (
    CLASS_OPTIONS,
    SYMBOL_OPTIONS,
    TYPE_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_debug_retention import replay


def test_debug_retention_model_separates_compiler_and_artifact_policies():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 500
    assert len(set(joint.values())) == 32
    assert len(set(artifacts.values())) == 16
    default = Profile("-O0", 5, (), (), ())
    symbols = Profile("-O0", 5, (), SYMBOL_OPTIONS, ())
    assert symbols.retain_symbols and not symbols.retain_types
    assert joint[default] != joint[symbols]
    assert artifacts[default] == artifacts[symbols]
    types_and_class = Profile("-O0", 5, TYPE_OPTIONS, (), CLASS_OPTIONS[::-1])
    assert types_and_class.retain_types and types_and_class.emit_class


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.known_gap_canary
def test_rebuild_debug_retention_schedules_and_class_diagnostics(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compiler schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["controls"]["original_client"] == 27
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [500, 32, 16]
    cert = full["certificate"]
    counts: Counter[str] = Counter()
    for name, row in full["rows"].items():
        joint_rep = cert["profile_to_representative"][name]
        artifact_rep = cert["artifact_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][joint_rep]["observation"], name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), name
        observed = row["observation"]
        assert observed["client"] == {"original": 27, "swapped": 72}
        counts[observed["checker"]["verdict"]] += 1
    assert counts == {"BREAKING": 200, "NO_CHANGE": 300}
    default = full["rows"]["O0--dwarf5--default--default--default"]["observation"]
    default_elf = default["original"]["linked"]
    assert default_elf["records"]["DebugKeyPacket"][0]["declaration"]
    assert default_elf["local_definitions"] == ["dormant_number", "unused_function"]
    retained = full["rows"][
        "O2--dwarf5---fno-eliminate-unused-debug-types--default---femit-class-debug-always"
    ]["observation"]["swapped"]["linked"]
    assert retained["records"]["UnusedRecord"][0]["fields"] == {"first": 0, "second": 4}
    assert any(
        record["fields"] == {"left": 12, "right": 8}
        for record in retained["records"]["DebugKeyPacket"]
    )
    assert retained["variables"] == {"dormant_number": "constant:37"}
    assert retained["functions"] == retained["local_definitions"] == []
    public = full["controls"]["public_comparisons"]
    assert public["declaration_layout_change"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    assert public["class_definition_layout_change"]["exit"] == 4
    assert (
        public["class_definition_layout_change"]["changes"].count(
            "type_field_offset_changed"
        )
        == 2
    )
    assert public["class_definition_same_layout"] == {
        "exit": 0,
        "verdict": "COMPATIBLE_WITH_RISK",
        "changes": ["public_surface_shrank", "type_removed"],
    }
