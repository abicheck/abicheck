# SPDX-License-Identifier: Apache-2.0
"""A private copy operation may be replaced with = delete in a public header."""

import os
import shutil
import subprocess
import sys

import pytest

from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize(
    "backend", ["clang", pytest.param("castxml", marks=pytest.mark.integration)]
)
def test_private_deleted_copy_operator(tmp_path, backend):
    tool = "clang++" if backend == "clang" else backend
    if sys.platform != "linux" or not shutil.which(tool) or not shutil.which("g++"):
        pytest.skip(f"Linux ELF regression requires {tool} and g++")
    cli = abicheck_command()
    env = {**os.environ, "ABICHECK_AST_FRONTEND": backend}
    binary = tmp_path / "libfoo.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-x", "c++", "-", "-o", binary],
        text=True,
        input='extern "C" int api() { return 1; }',
        check=True,
    )
    header = tmp_path / "foo.hpp"
    snapshots = []
    for version, suffix in enumerate(["", " = delete"]):
        header.write_text(
            f'class Foo {{ Foo(const Foo&){suffix}; Foo& operator=(const Foo&){suffix}; }}; extern "C" int api();'
        )
        snapshot = tmp_path / f"{version}.json"
        snapshots.append(snapshot)
        subprocess.run(
            [*cli, "dump", binary, "-H", header, "-o", snapshot], env=env, check=True
        )
        from abicheck.serialization import load_snapshot

        captured = load_snapshot(snapshot)
        assert captured.ast_producer == backend
        if version == 0:
            assert any(
                fn.access == "private" and "aS" in fn.mangled
                for fn in captured.declarations.functions
            )
    subprocess.run(
        [*cli, "compare", *snapshots, "-o", f"markdown={tmp_path}/report.md"],
        check=True,
    )
