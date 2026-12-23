# SPDX-License-Identifier: Apache-2.0
"""Recompile a consumer and relink its old object against each edited API."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from abiforge.model.native_declarations import EDITS
from abiforge.run.native_declarations import exercise


@pytest.mark.integration
@pytest.mark.parametrize("name", EDITS)
def test_native_declaration_edit(tmp_path: Path, name: str) -> None:
    if sys.platform != "linux" or not all(
        shutil.which(tool) for tool in ("g++", "nm", "castxml")
    ):
        pytest.skip("needs Linux, g++, nm and CastXML")
    row = exercise(tmp_path, name)
    kinds = {kind.lower() for kind in row["kinds"]}
    if name in ("aggregate", "designated"):
        assert "type_aggregate_lost" in kinds
    elif name == "thread_storage":
        assert "var_thread_local_changed" in kinds
    elif name == "weak":
        assert "declaration_weak_changed" in kinds
    elif name.endswith("_label"):
        assert "declaration_asm_label_changed" in kinds
    elif name == "function_default":
        assert "template_param_default_changed" in kinds
    else:
        assert "func_consteval_added" in kinds
