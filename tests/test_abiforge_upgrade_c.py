# SPDX-License-Identifier: Apache-2.0
"""Independent C upgrade probes on stripped checklist operators."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.model.l2_checklist import targets
from abiforge.model.seeds import C_SEED, ELF_SEED, Seed
from abiforge.operators import OP_BY_NAME
from abiforge.run.harness import Built, build_library
from abiforge.run.l2_checklist import _config
from abiforge.run.upgrade_c import EDITS, witness

CORE = {"func_param_type_change", "func_return_type_change", "typedef_retarget"}
SOURCE = CORE | {
    "func_became_variadic",
    "tls_object_grew",
    "union_member_removed",
    "union_member_retyped",
}
LAYOUT = {"record_became_packed", "var_alignment_raised"}


def test_c_upgrade_edits_cover_the_expected_registry_pairs() -> None:
    assert EDITS == SOURCE | LAYOUT | {"field_became_bitfield"}
    assert {(t.seed, t.edit) for t in targets().values() if t.edit in EDITS} == {
        ("c_core" if edit in CORE else "c_elf", edit) for edit in EDITS
    }


def _built(seed: Seed, directory: Path, edit: str | None = None) -> Built:
    cfg = _config("c", "castxml", edit or "")
    overrides = OP_BY_NAME[edit].edit(seed.roles) if edit else None
    lib = build_library(seed, cfg, directory, overrides)
    return Built(lib.dir, lib.so, lib.header, snapshot=None)


_native = pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("gcc", "readelf", "strip")),
    reason="Linux x86-64 with GCC and GNU binutils",
)


@_native
@pytest.mark.integration
@pytest.mark.parametrize("edit", sorted(EDITS))
def test_c_upgrade_effect_and_unchanged_control(edit: str, tmp_path: Path) -> None:
    seed = C_SEED if edit in CORE else ELF_SEED
    old = _built(seed, tmp_path / "old")
    new = _built(seed, tmp_path / "new", edit)
    result = witness(edit, old, new, tmp_path)
    if edit in SOURCE:
        assert result["outcome"] == "source-break"
        diagnostic = (
            "has no member named 'f'"
            if edit == "union_member_removed"
            else "incompatible-pointer-types"
        )
        assert diagnostic in str(result["diagnostic"])
        assert result["client"] != result["adapted"]
    elif edit == "field_became_bitfield":
        assert result["outcome"] == "binary-break"
        assert result["old"] == [27, 18, 17]
        assert result["new"] == [11, 2, 17]
    elif edit == "record_became_packed":
        assert result["outcome"] == "layout-only"
        assert result["size_bytes"] == [8, 5]
        assert result["b_offset_bytes"] == [4, 1]
    else:
        assert result["outcome"] == "layout-only"
        assert result["alignment_bytes"] == [16, 64]
    with pytest.raises(
        ValueError,
        match="client compile failed|expected rejection|unexpected signed bit-field",
    ):
        witness(edit, old, old, tmp_path)


@_native
@pytest.mark.integration
def test_member_retype_cannot_substitute_for_removal(tmp_path: Path) -> None:
    old = _built(ELF_SEED, tmp_path / "old")
    retyped = _built(ELF_SEED, tmp_path / "retyped", "union_member_retyped")
    with pytest.raises(ValueError, match="expected rejection"):
        witness("union_member_removed", old, retyped, tmp_path)
