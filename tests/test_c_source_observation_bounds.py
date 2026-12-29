# SPDX-License-Identifier: Apache-2.0
"""Use a real Clang AST to test the boundaries of the C source abstractions."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceAbiTu
from abicheck.buildsource.source_extractors.clang_parameter_effects import (
    collect_parameter_effects,
)
from abicheck.buildsource.source_extractors.clang_scalar_history import (
    collect_scalar_histories,
)
from abicheck.buildsource.source_link_metadata import fold_function_observations


def test_incomplete_translation_unit_does_not_supply_a_function_observation() -> None:
    before = {"run": {"": "invoke callback parameter[1]"}}
    conflict = {"run": {}}
    assert fold_function_observations((before, conflict, before), {"run"}) == {}
    assert fold_function_observations((before, before), {"other"}) == {}
    assert fold_function_observations((before, before), {"run"}) == before
    assert SourceAbiTu.from_dict({}).parameter_effects == {}
    assert SourceAbiSurface.from_dict({}).scalar_histories == {}


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang") is None, reason="requires Clang AST JSON")
def test_c_source_body_shape_withholds_unmodeled_observations(tmp_path: Path) -> None:
    source = tmp_path / "fixture.c"
    source.write_text(
        """\
#include <stdlib.h>
#include <string.h>
extern int opaque(int);
void one_guard(unsigned key, int *item) {
    if (key == 1) free(item);
    return;
}
void dead_branch(int *item) {
    if (0) free(item);
    return;
}
void independent_guards(unsigned first, unsigned second, int *item) {
    if (first == 1) free(item);
    if (second == 2) free(item);
    return;
}
void early_return(unsigned key, int *item) {
    if (key == 1) return;
    free(item);
    return;
}
void zero_byte_write(unsigned key, unsigned limit, char *buffer) {
    if (key == 1) memset(buffer, 1, 0);
    else memset(buffer, 1, 2u + limit);
    return;
}
int supported(unsigned key, int value) {
    static unsigned opened;
    if (key == 1) { ++opened; }
    key = opened - 1;
    const unsigned count = key;
    return count == 1 ? 29 : value;
}
int external_state(unsigned key, int value) {
    static unsigned opened;
    if (key == 1) { ++opened; }
    return opaque(opened);
}
""",
        encoding="utf-8",
    )
    ast = json.loads(
        subprocess.check_output(
            ["clang", "-std=c17", "-Xclang", "-ast-dump=json", "-fsyntax-only", source],
            text=True,
            timeout=20,
        )
    )
    effects = collect_parameter_effects(ast)
    assert effects["one_guard"] == {
        "": "no modeled direct calls",
        "0:1": "call free on parameter[1]",
    }
    assert effects["dead_branch"] == {"": "no modeled direct calls"}
    assert effects["independent_guards"] == effects["early_return"] == {}
    assert effects["zero_byte_write"] == {
        "": "call memset on parameter[2] with length parameter[1] + 2",
        "0:1": "no modeled direct calls",
    }
    histories = collect_scalar_histories(ast)
    assert histories["external_state"] == {}
    assert len(histories["supported"]) == 120
    assert histories["supported"]["0"] == "argument[1]"
    assert histories["supported"]["1,2,1,0"] == "29"
    tu = SourceAbiTu(parameter_effects=effects, scalar_histories=histories)
    restored = SourceAbiTu.from_dict(tu.to_dict())
    assert restored.parameter_effects == effects
    assert restored.scalar_histories == histories
