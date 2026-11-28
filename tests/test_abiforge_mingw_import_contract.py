"""A MinGW optimization rebuild can preserve declared calls and remove a DLL import."""

import json
import shutil
import subprocess

import pytest

from abiforge.model.seeds import SEED_BY_NAME
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
def test_optimized_dll_satisfies_declared_imports_but_loses_old_export(tmp_path):
    pefile = pytest.importorskip("pefile")
    cxx = shutil.which("x86_64-w64-mingw32-g++") or shutil.which(
        "x86_64-w64-mingw32-g++-posix"
    )
    if not cxx:
        pytest.skip("requires MinGW GCC for x86-64")
    seed = SEED_BY_NAME["cxx_stdlib"]
    header, source = seed.render({})
    (tmp_path / seed.header_name).write_text(header)
    (tmp_path / "seed.cpp").write_text(source)

    def compile_with(*args):
        subprocess.run(
            [cxx, "-g", "-std=c++17", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    def exports(path):
        with pefile.PE(str(path)) as image:
            return {entry.name for entry in image.DIRECTORY_ENTRY_EXPORT.symbols}

    for opt in ("O0", "O2"):
        (tmp_path / opt).mkdir()
        compile_with(
            "-" + opt,
            "-shared",
            "seed.cpp",
            "-o",
            f"{opt}/edit.dll",
            f"-Wl,--out-implib,{opt}/libedit.a",
        )
    old = exports(tmp_path / "O0/edit.dll")
    new = exports(tmp_path / "O2/edit.dll")
    length = b"_ZNSt11char_traitsIcE6lengthEPKc"
    if length not in old - new:
        pytest.skip("this MinGW toolchain retains the same char_traits length export")
    # Link both executables once, with the import library of the original DLL.
    for name, body in (
        (
            "public",
            '#include "edit_seed.h"\nint main(){ std::string s("ABI"); return greet(s)!="hi ABI" || name_len(s)!=3 || add_ints(20,22)!=42; }',
        ),
        (
            "frozen",
            '#include <cstddef>\nextern std::size_t length(const char*) asm("'
            + length.decode()
            + '");\nint main(){ return length("abc")!=3; }',
        ),
    ):
        (tmp_path / "main.cpp").write_text(body)
        runtime = ["-lstdc++"] if name == "public" else []
        compile_with("-O2", "main.cpp", *runtime, "-LO0", "-ledit", "-o", f"{name}.exe")
        with pefile.PE(str(tmp_path / f"{name}.exe")) as image:
            imported = {
                entry.name
                for dll in image.DIRECTORY_ENTRY_IMPORT
                if dll.dll.lower() == b"edit.dll"
                for entry in dll.imports
            }
        assert imported and imported <= old
        if name == "public":
            assert imported <= new
        else:
            assert imported - new == {length}

    report = tmp_path / "report.json"
    cmd = abicheck_command(
        "compare",
        tmp_path / "O0/edit.dll",
        tmp_path / "O2/edit.dll",
        "-o",
        f"json={report}",
    )
    compared = subprocess.run(cmd, capture_output=True, text=True)
    assert compared.returncode == 4, compared.stderr
    result = json.loads(report.read_text())
    assert result["verdict"] == "BREAKING"
    assert any(
        row["symbol"] == length.decode() and row["kind"] == "func_removed"
        for row in result["changes"]
    )

    from abicheck.checker import compare
    from abicheck.dumper import dump

    baseline = dump(tmp_path / "O0/edit.dll", [], version="old")
    candidate = dump(tmp_path / "O2/edit.dll", [], version="new")
    compared_snapshots = compare(baseline, candidate)
    assert compared_snapshots.verdict.value == "BREAKING"
    assert any(
        change.symbol == length.decode()
        and change.kind.value == "func_removed_elf_only"
        for change in compared_snapshots.changes
    )
