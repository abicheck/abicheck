# SPDX-License-Identifier: Apache-2.0
"""Reconcile source target attributes, LLVM features and the input witness."""

from __future__ import annotations

import re
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from abicheck._compiler_options import clang_ast_dump_tail
from abicheck.extract.cache_dep_manifest import DepManifest
from abicheck.extract.headers.clang import c_target_vector_probe as probe


@pytest.mark.parametrize("cxx", [False, True])
@pytest.mark.parametrize(
    ("status", "stale_manifest", "expected"),
    [(0, False, "32"), (1, False, "unknown"), (0, True, "unknown")],
)
def test_target_width_requires_a_successful_probe_over_the_same_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cxx: bool,
    status: int,
    stale_manifest: bool,
    expected: str,
) -> None:
    root = {
        "inner": [
            {
                "kind": "FunctionDecl",
                "name": "wide",
                "mangledName": "wide",
                "inner": [{"kind": "TargetAttr"}],
            }
        ]
    }
    ast_lines = ["|-FunctionDecl 0x1 wide 'void (void)'", '  `-TargetAttr 0x2 "avx"']
    if cxx:
        root = {"inner": [{"kind": "LinkageSpecDecl", "language": "C", **root}]}
        ast_lines = ["|-LinkageSpecDecl 0x0 C", *("  " + line for line in ast_lines)]

    ast_file = tmp_path / "target.ast"
    ast_file.write_text("\n".join(ast_lines), encoding="utf-8")
    source_header = tmp_path / "public.h"
    source_header.touch()
    witness = DepManifest(
        absent=frozenset({str(source_header)}) if stale_manifest else frozenset()
    )

    def command(source: Path) -> list[str]:
        return ["clang", "-x", "c++" if cxx else "c", *clang_ast_dump_tail(str(source))]

    def run_ast(argv, *, timeout, on_created):
        assert argv[-2] == "-ast-dump"
        assert timeout > 0
        on_created(ast_file)
        return CompletedProcess(argv, 0, "", "")

    def compile_llvm(argv, *, capture_output, text, timeout):
        assert argv[-5:-3] == ["-S", "-emit-llvm"]
        assert argv[-2:] == ["-o", "-"]
        assert capture_output and text and timeout > 0
        source = Path(argv[-3]).read_text(encoding="utf-8")
        assert source.startswith('extern "C" ' if cxx else "__attribute__")
        assert 'target("avx")' in source
        (helper,) = re.findall(r"void (\w+)\(void\)", source)
        ir = f"""target triple = "x86_64-pc-linux-gnu"
define void @{helper}() #0 {{ ret void }}
attributes #0 = {{ "target-features"="+sse2,+avx" }}
"""
        return CompletedProcess(argv, status, ir, "")

    monkeypatch.setattr(probe, "run_bounded", compile_llvm)
    probe.record_c_target_vector_widths(
        root, [source_header], command, run_ast, witness, cxx=cxx
    )

    assert probe.c_target_vector_widths(root) == {"wide": expected}
    assert not ast_file.exists()


@pytest.mark.parametrize("cxx", [False, True])
@pytest.mark.parametrize(
    ("spelling", "asked"),
    [
        ("unsigned char (unsigned char, unsigned int, unsigned int *)", False),
        ("void (void)", False),
        ("double (const char *, long long) noexcept", False),
        ("__m256 (__m256)", True),
        ("void (struct Wide)", True),
        ("void (real)", True),
        ("void (bool)", True),
        ("void (float __attribute__((vector_size(32))))", True),
        ("void (int, ...)", True),
        (None, True),
    ],
)
def test_clang_is_asked_only_where_a_vector_may_cross_the_call(
    tmp_path: Path, cxx: bool, spelling: str | None, asked: bool
) -> None:
    node: dict[str, object] = {
        "kind": "FunctionDecl",
        "name": "f",
        "mangledName": "f",
        "inner": [{"kind": "TargetAttr"}],
    }
    if spelling is not None:
        node["type"] = {"qualType": spelling}
    root: dict[str, object] = {"inner": [node]}
    if cxx:
        root = {"inner": [{"kind": "LinkageSpecDecl", "language": "C", **root}]}
    runs: list[object] = []

    def run_ast(argv, *, timeout, on_created):
        runs.append(argv)
        return CompletedProcess(argv, 1, "", "")

    probe.record_c_target_vector_widths(
        root,
        [tmp_path / "api.h"],
        lambda source: ["clang", *clang_ast_dump_tail(str(source))],
        run_ast,
        DepManifest(),
        cxx=cxx,
    )

    assert bool(runs) is asked
    assert probe.c_target_vector_widths(root) == {"f": "unknown"}
