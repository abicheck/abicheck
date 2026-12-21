# SPDX-License-Identifier: Apache-2.0
"""F2: ABIForge and live CLI scope the same stripped input before comparing it."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from abicheck.model import AbiSnapshot
from abicheck.workflows.dump import native
from abiforge.checkers.abicheck import (
    CHECKER,
    PUBLIC_DUMP_ENV,
    round_trip_snapshot,
    snapshot,
    verify_release_evidence,
)
from tests._abicheck_subprocess import abicheck_command, abicheck_env


@pytest.mark.parametrize("with_headers", [True, False])
def test_adapter_routes_roots_before_scoping(
    tmp_path: Path, with_headers: bool
) -> None:
    header = tmp_path / "api.h"
    header.touch()
    directory = tmp_path / "public"
    directory.mkdir()
    root = tmp_path / "search"
    root.mkdir()
    headers = [header, directory] if with_headers else []
    dump = AbiSnapshot("libapi.so", "1")
    with patch.object(native, "run_dump", return_value=dump) as capture:
        snapshot(
            tmp_path / "libapi.so",
            headers,
            version="1",
            is_cxx=False,
            backend="castxml",
            gcc_options=None,
            public_dump=True,
            include_roots=[root] if with_headers else [],
        )
    capture.assert_called_once()
    args = capture.call_args.kwargs
    assert args["public_headers"] == ([header] if with_headers else None)
    assert args["public_header_dirs"] == ([directory] if with_headers else None)
    assert (
        args["includes"]
        == args["public_include_search_dirs"]
        == ([root] if with_headers else None)
    )


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF and libstdc++")
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("edit", ["dual-abi", "hidden"])
def test_scope_precedes_export_mismatch(
    tmp_path: Path, backend: str, edit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old linker name disappears, its header dependency does not."""
    if not shutil.which("g++") or not shutil.which(backend):
        pytest.skip(f"needs g++ and {backend}")
    # Exercise both routes the corpus uses, including the checklist's opt-in.
    monkeypatch.delenv(PUBLIC_DUMP_ENV, raising=False)
    if edit == "hidden":
        monkeypatch.setenv(PUBLIC_DUMP_ENV, "1")
    header = tmp_path / "api.hpp"
    header.write_text(
        "#include <iosfwd>\nint call(const std::string *);\nint entry();\n",
        encoding="utf-8",
    )
    source = (
        '#include "api.hpp"\nint call(const std::string *) { return 15; }\n'
        '__attribute__((visibility("default"))) int entry() { return 16; }\n'
    )
    libraries = []
    operands = []
    for version, abi, visibility in (
        ("old", 1, "default"),
        ("new", int(edit != "dual-abi"), "hidden" if edit == "hidden" else "default"),
    ):
        library = tmp_path / version / "libapi.so"
        library.parent.mkdir()
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O2",
                "-g0",
                "-s",
                "-fPIC",
                "-shared",
                f"-D_GLIBCXX_USE_CXX11_ABI={abi}",
                f"-fvisibility={visibility}",
                "-x",
                "c++",
                "-",
                "-o",
                library,
            ],
            input=source,
            text=True,
            cwd=tmp_path,
            check=True,
            timeout=60,
        )
        libraries.append(library)
        snap = snapshot(
            library,
            [header],
            version=version,
            is_cxx=True,
            backend=backend,
            compiler="g++",
            gcc_options="-std=c++17",
            public_dump=edit == "dual-abi",
        )
        verify_release_evidence(snap, backend)
        operands.append(round_trip_snapshot(snap, tmp_path / f"{version}.json"))

    report = tmp_path / "live.json"
    cli = subprocess.run(
        abicheck_command("compare", *libraries, "-H", header, "-o", f"json={report}"),
        env=abicheck_env({"ABICHECK_AST_FRONTEND": backend}),
        capture_output=True,
        text=True,
        timeout=150,
    )
    assert cli.returncode == 4, cli.stderr
    live = json.loads(report.read_text(encoding="utf-8"))
    judged = CHECKER.judge(*operands)
    assert judged.verdict == live["verdict"] == "BREAKING"
    findings = {(f.kind, f.symbol) for f in judged.findings}
    assert findings == {(f["kind"].upper(), f["symbol"]) for f in live["changes"]}
    assert any(kind == "FUNC_VISIBILITY_CHANGED" for kind, _ in findings)
    assert (
        ("GLIBCXX_DUAL_ABI_CHANGED", "<glibcxx-dual-abi>") in findings
        if edit == "dual-abi"
        else all(kind != "GLIBCXX_DUAL_ABI_CHANGED" for kind, _ in findings)
    )
    # Keep the reachable declaration, never every template in <iosfwd>.
    if backend == "castxml":
        for snap in operands:
            names = {r.name for r in snap.declarations.types}
            assert "basic_string<char>" in names
            assert "basic_string<wchar_t>" not in names
    assert not {f.kind for f in CHECKER.judge(*reversed(operands)).findings} & {
        "TYPE_ADDED",
        "TYPE_REMOVED",
    }
