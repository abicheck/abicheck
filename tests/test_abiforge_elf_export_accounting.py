# SPDX-License-Identifier: Apache-2.0
"""Compare per-name ELF accounting against independently compiled exports."""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest
from _abicheck_subprocess import abicheck_command

from abiforge.run.elf_export_accounting import account


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="requires GNU ELF tools")
def test_export_accounting_includes_parameter_changes_and_dependency_leaks(tmp_path):
    if not shutil.which("g++") or not shutil.which("readelf"):
        pytest.skip("requires g++ and GNU readelf")
    images = []
    for side, argument, extra in (
        (
            "old",
            "int",
            "template void std::vector<int>::reserve(size_t);\n"
            "template void std::vector<sdk::Record>::reserve(size_t);",
        ),
        ("new", "long", ""),
    ):
        library = tmp_path / f"{side}.so"
        subprocess.run(
            [
                "g++",
                "-g",
                "-shared",
                "-fPIC",
                "-O0",
                "-x",
                "c++",
                "-",
                "-Wl,--no-as-needed",
                "-lstdc++",
                "-o",
                str(library),
            ],
            input=(
                "#include <vector>\n#include <stddef.h>\n"
                f"namespace sdk {{ struct Record {{ int value; }}; "
                f"long execute({argument} x) {{ return x; }} }}\n"
                f"{extra}\n"
            ),
            text=True,
            check=True,
        )
        images.append(library)

    result = account(*images, tmp_path / "report", 60)
    assert result["status"] == "measured"
    attributed = result["attributed"]
    assert attributed["_ZN3sdk7executeEi"] == ["func_params_changed"]
    assert attributed["_ZNSt6vectorIiSaIiEE7reserveEm"] == [
        "symbol_leaked_from_dependency_changed"
    ]
    assert attributed["_ZNSt6vectorIN3sdk6RecordESaIS1_EE7reserveEm"] == [
        "func_removed"
    ]


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="requires GNU ELF tools")
def test_export_accounting_includes_compiler_emitted_guard(tmp_path):
    if not shutil.which("g++") or not shutil.which("readelf"):
        pytest.skip("requires g++ and GNU readelf")
    images = []
    for side, source in (
        (
            "old",
            """
         extern int initial();
         inline int &counter() { static int value = initial(); return value; }
         extern "C" int read_counter() { return counter(); }
         """,
        ),
        ("new", 'extern "C" int read_counter() { return 0; }'),
    ):
        library = tmp_path / f"{side}.so"
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-O0", "-x", "c++", "-", "-o", str(library)],
            input=source,
            text=True,
            check=True,
        )
        images.append(library)

    result = account(*images, tmp_path / "report", 60)
    assert result["status"] == "measured"
    assert result["expected"] == 3
    assert result["attributed"]["_ZGVZ7countervE5value"] == ["var_removed_elf_only"]
    assert result["missing"] == []


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="requires GNU ELF tools")
@pytest.mark.parametrize("archive", [False, True], ids=["elf-object", "archive"])
def test_relocatable_definitions_are_accounted_for(tmp_path, archive):
    tools = ("cc", "ar", "readelf") if archive else ("clang", "readelf")
    if any(shutil.which(tool) is None for tool in tools):
        pytest.skip(f"requires {', '.join(tools)}")
    inputs = []
    runtime_name = "_ZSt3foov" if archive else "__libc_probe"
    removed = (
        "int withdrawn(void) { return 1; }\n"
        f'int runtime_def(void) __asm__("{runtime_name}");\n'
        "int runtime_def(void) { return 2; }"
    )
    for side, extra in (("old", removed), ("new", "")):
        obj = tmp_path / f"{side}.o"
        subprocess.run(
            [tools[0], "-c", "-x", "c", "-", "-o", str(obj)],
            input=f"int retained(void) {{ return 0; }}\n{extra}",
            text=True,
            check=True,
        )
        if archive:
            container = tmp_path / f"{side}.a"
            subprocess.run(["ar", "rcs", str(container), str(obj)], check=True)
            inputs.append(container)
        else:
            inputs.append(obj)

    result = account(*inputs, tmp_path / "report", 60)
    assert result["status"] == "measured"
    assert result["verdict"] == "BREAKING"
    assert result["expected"] == 2
    assert result["attributed"] == {
        runtime_name: ["func_removed_elf_only"],
        "withdrawn": ["func_removed_elf_only"],
    }
    assert result["missing"] == []


@pytest.mark.integration
def test_coff_archive_pair_preserves_decorated_link_names(tmp_path):
    # Apple's ar writes a Darwin ranlib index. The independent GNU
    # readelf oracle needs a GNU index even for MSVC-targeted objects.
    archiver = ["llvm-ar", "--format=gnu"] if shutil.which("llvm-ar") else ["ar"]
    if any(shutil.which(tool) is None for tool in ("clang", archiver[0], "readelf")):
        pytest.skip("requires clang, GNU or LLVM ar and GNU readelf")
    archives = []
    for side, extra in (("old", "int withdrawn() { return 1; }"), ("new", "")):
        obj = tmp_path / f"{side}.obj"
        archive = tmp_path / f"{side}.lib"
        subprocess.run(
            [
                "clang",
                "--target=x86_64-pc-windows-msvc",
                "-x",
                "c++",
                "-c",
                "-",
                "-o",
                str(obj),
            ],
            input=f"int retained() {{ return 0; }}\n{extra}",
            text=True,
            check=True,
        )
        subprocess.run([*archiver, "rcs", str(archive), str(obj)], check=True)
        archives.append(archive)

    result = account(*archives, tmp_path / "report", 60)
    assert result["status"] == "measured", result
    assert result["verdict"] == "BREAKING"
    assert result["expected"] == 1
    assert result["attributed"] == {"?withdrawn@@YAHXZ": ["func_removed_elf_only"]}
    assert result["missing"] == []

    unindexed = tmp_path / "unindexed.lib"
    subprocess.run(
        [*archiver, "rcS", str(unindexed), str(tmp_path / "new.obj")], check=True
    )
    refusal = subprocess.run(
        abicheck_command("compare", archives[0], unindexed),
        capture_output=True,
        text=True,
        check=False,
    )
    assert refusal.returncode == 64
    assert "no symbol index" in refusal.stderr
