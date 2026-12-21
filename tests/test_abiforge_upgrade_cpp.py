# SPDX-License-Identifier: Apache-2.0
"""The independent C++ upgrade observations target the original checklist edits."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.model.l2_checklist import targets
from abiforge.model.seeds import XCXX_SEED
from abiforge.operators import OP_BY_NAME
from abiforge.run.harness import Built, build_library
from abiforge.run.l2_checklist import _config
from abiforge.run.upgrade_cpp import EDITS, witness

# Keep the list independent of client source generation. Sharing a symbol
# does not make the C namesake and withdrawn-definition cases interchangeable.
LOST = {
    "class_visibility_hidden": "_ZTI3KTV",
    "declared_function_export_became_c_namesake": "_Z8kdl_gonei",
    "declared_function_lost_definition": "_Z8kdl_gonei",
    "explicit_instantiation_dropped": "_Z6ktwiceIdET_S0_",
    "exported_instantiation_default_changed": "_Z4kdtaIiiET0_T_",
    "extern_c_linkage_removed": "cfun",
    "function_became_customization_object": "_ZN2kc7kc_swapEi",
    "inline_namespace_version_bumped": "_ZN2kv2v14kv_fEi",
}
SOURCE = {
    "handle_typedef_retargeted",
    "template_param_argument_changed",
    "template_return_argument_changed",
}
OFFSETS = {
    "diamond_construction_tables_reordered": {"KVLeft": 8, "KVRight": 0},
    "virtual_bases_reordered": {"KVA": 16, "KVB": 12},
    "vtt_grew": {"sizeof": 48, "VA": 16},
}


def test_cpp_supplement_covers_registered_uses() -> None:
    assert EDITS == LOST.keys() | SOURCE | OFFSETS.keys()
    assert EDITS <= {t.edit for t in targets().values() if t.seed == "cxx_more"}


def _built(directory: Path, edit: str | None = None) -> Built:
    cfg = _config("c++", "castxml", edit or "")
    lib = build_library(
        XCXX_SEED,
        cfg,
        directory,
        OP_BY_NAME[edit].edit(XCXX_SEED.roles) if edit else None,
    )
    # The independent witnesses cannot read any checker result.
    return Built(lib.dir, lib.so, lib.header, snapshot=None)


_native = pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("g++", "gcc", "nm", "readelf", "strip")),
    reason="Linux x86-64 with GCC, G++ and GNU binutils",
)


@pytest.fixture(scope="module")
def old(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return _built(tmp_path_factory.mktemp("cpp-provider"))


@_native
@pytest.mark.integration
@pytest.mark.parametrize("edit", sorted(EDITS))
def test_cpp_upgrade_effect(edit: str, old: Built, tmp_path: Path) -> None:
    changed = _built(tmp_path / "replacement", edit)
    result = witness(edit, old, changed, tmp_path)
    if edit in LOST:
        assert result["outcome"] == "binary-break"
        assert result["symbol"] == LOST[edit]
        exits = result["client_exits"]
        assert isinstance(exits, list)
        assert exits[0] == 0 and exits[1] > 0
    elif edit in SOURCE:
        assert result["outcome"] == "source-break"
        assert result["accepted_control"] != result["rejected_use"]
    else:
        assert result["outcome"] == "layout-only"
        sizes = result["bytes"]
        assert isinstance(sizes, dict)
        assert sizes["old"] != sizes["new"] == OFFSETS[edit]


@_native
@pytest.mark.integration
@pytest.mark.parametrize(
    "edit", ["explicit_instantiation_dropped", "handle_typedef_retargeted", "vtt_grew"]
)
def test_cpp_unchanged_provider_cannot_discharge_edit(
    edit: str, old: Built, tmp_path: Path
) -> None:
    with pytest.raises(
        ValueError, match="replacement exports|old client use|VB2 layout"
    ):
        witness(edit, old, old, tmp_path)


@_native
@pytest.mark.integration
def test_cpp_namesake_cannot_substitute_for_deletion(
    old: Built, tmp_path: Path
) -> None:
    namesake = _built(
        tmp_path / "namesake", "declared_function_export_became_c_namesake"
    )
    with pytest.raises(ValueError, match="C namesake"):
        witness("declared_function_lost_definition", old, namesake, tmp_path)


@_native
@pytest.mark.integration
def test_cpp_unrelated_type_error_cannot_discharge_edit(
    old: Built, tmp_path: Path
) -> None:
    edit = "handle_typedef_retargeted"
    changed = _built(tmp_path / "replacement", edit)
    header = changed.header.read_text(encoding="utf-8")
    changed.header.write_text(
        header.replace("typedef void* khandle;", "typedef char* khandle;"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="client compile failed"):
        witness(edit, old, changed, tmp_path)
