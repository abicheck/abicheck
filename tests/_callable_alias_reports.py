"""Check callable alias reports from live headers and frozen snapshots."""

import json
import os
import platform
import shutil
import subprocess

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import run
from abiforge.run.toolchains import _identify, std_flag_for_driver
from tests._abicheck_subprocess import abicheck_command

# The "reference" cell replays every row to certify the "lean" selection, so only
# the weekly full matrix (or a ``ci:full`` pull request) runs it.
REFERENCE_AND_LEAN = [
    pytest.param(
        False, id="reference", marks=pytest.mark.sparse_matrix(full_only=True)
    ),
    pytest.param(True, id="lean"),
]


def require_modern_clang(tmp_path, monkeypatch):
    """Use the same supported Clang for the compiled oracle and the checker."""
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64")
    installed = _identify("clang++")
    if installed and installed[0] == "clang" and installed[1] >= 19:
        return
    clang = shutil.which("clang-19")
    clangxx = shutil.which("clang++-19")
    if not clang or not clangxx:
        pytest.skip("requires Clang 19 or newer")
    drivers = tmp_path / "clang-drivers"
    drivers.mkdir()
    (drivers / "clang").symlink_to(clang)
    (drivers / "clang++").symlink_to(clangxx)
    monkeypatch.setenv("PATH", str(drivers), prepend=os.pathsep)


def require_pack_index_standard(tmp_path, backend, monkeypatch):
    require_modern_clang(tmp_path, monkeypatch)
    if not shutil.which("nm") or (backend == "castxml" and not shutil.which("castxml")):
        pytest.skip(f"requires nm and the {backend} header frontend")
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("clang++ cannot select C++26")
    macros = run(
        ["clang++", f"-std={standard}", "-dM", "-E", "-x", "c++", "-"], tmp_path, ""
    ).stdout
    if "#define __cpp_pack_indexing " not in macros:
        pytest.skip("clang++ lacks C++26 pack indexing")
    return standard


def assert_callable_alias_reports(
    tmp_path,
    backend,
    expected,
    checked,
    *,
    cc="g++",
    standard="c++17",
    castxml_compiler=None,
    assert_handle_stability=False,
    public_headers=(),
    exit_code=4,
):
    flag = f"-std={standard}"
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(
            snapshot(
                library,
                (header, *public_headers),
                version="1",
                is_cxx=True,
                backend=backend,
                compiler=castxml_compiler if backend == "castxml" else None,
                gcc_options=flag,
            ),
            path,
        )
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        f"compile.std={standard}",
    ]
    for header in public_headers:
        live.extend(("-H", f"old={header}", "-H", f"new={header}"))
    if backend == "castxml" and castxml_compiler is not None:
        live.extend(("--set", f"compile.compiler={castxml_compiler}"))
    for index, inputs in enumerate((live, frozen)):
        output = tmp_path / f"composed-changes-{index}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert proc.returncode == exit_code, proc.stderr
        report_changes = json.loads(output.read_text())["changes"]
        changes = {
            row["symbol"]: row
            for row in report_changes
            if row["kind"] == "typedef_base_changed" and row["symbol"] in checked
        }
        assert set(changes) == expected
        if assert_handle_stability:
            assert not {
                row["symbol"]
                for row in report_changes
                if row["kind"] == "handle_type_changed"
            } & (checked - expected)
        statements = [
            '#include "owners.hpp"',
            'namespace before {\n#include "old/api.hpp"\n}',
            'namespace after {\n#include "new/api.hpp"\n}',
            *(
                f"static_assert(__is_same({side}::{name}, {change[field]}));"
                for name, change in sorted(changes.items())
                for side, field in (("before", "old_value"), ("after", "new_value"))
            ),
        ]
        run(
            [
                cc,
                flag,
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            "\n".join(statements),
        )
