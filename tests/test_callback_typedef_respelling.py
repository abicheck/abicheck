# SPDX-License-Identifier: Apache-2.0
"""Compare real ELF exports whose C declarations spell callbacks differently."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.dumper import dump
from abicheck.model import AbiSnapshot
from abicheck.serialization import load_snapshot, save_snapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture"),
]


def _build_snapshot(directory: Path, declarations: str) -> AbiSnapshot:
    compiler = shutil.which("g++")
    if compiler is None or shutil.which("castxml") is None:
        pytest.skip("requires g++ and CastXML")
    directory.mkdir()
    header = directory / "callbacks.h"
    source = directory / "callbacks.cpp"
    library = directory / "libcallbacks.so"
    header.write_text(declarations, encoding="utf-8")
    definitions = [
        line.removesuffix(";") + " {}\n"
        for line in declarations.splitlines()
        if line.startswith('extern "C" ')
    ]
    source.write_text(
        '#include "callbacks.h"\n' + "".join(definitions),
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "-shared", "-fPIC", str(source), "-o", str(library)], check=True
    )
    return dump(library, [header], header_backend="castxml", public_headers=[header])


def test_c_callback_typedef_respelling_preserves_real_parameter_change(tmp_path: Path):
    old = _build_snapshot(
        tmp_path / "old",
        'extern "C" void compatible(void (*cb)(void *));\n'
        'extern "C" void breaking(void (*cb)(void *));\n',
    )
    new = _build_snapshot(
        tmp_path / "new",
        "typedef void (*cleanup)(void *);\n"
        "typedef void (*new_cleanup)(int *);\n"
        'extern "C" void compatible(cleanup cb);\n'
        'extern "C" void breaking(new_cleanup cb);\n',
    )
    assert old.function_map["compatible"].params[0].type == "void (*)(void*)"
    assert new.function_map["compatible"].params[0].type == "cleanup"
    assert new.declarations.typedefs_qualified["cleanup"] == "void (*)(void*)"
    old_path, new_path = tmp_path / "old.json", tmp_path / "new.json"
    save_snapshot(old, old_path)
    save_snapshot(new, new_path)
    for before, after in (
        (old, new),
        (load_snapshot(old_path), load_snapshot(new_path)),
    ):
        changes = [
            change.symbol
            for change in compare(before, after).changes
            if change.kind == ChangeKind.FUNC_PARAMS_CHANGED
        ]
        assert changes == ["breaking"]
