"""Source-only names do not depend on the target's symbol decoration."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.source_names import source_name_entries

pytestmark = pytest.mark.integration

HEADER = """
struct Base { int g(int); static int s(int); };
struct User : Base { using Base::g; int g(const char *); };
struct Hider : Base { int g(const char *); };
namespace n { int moved(int); }
namespace m { using n::moved; }
int f() = delete;
int over(int); int over(double) = delete;
[[nodiscard]] int must(int);
extern "C" [[nodiscard]] int c_must(int);
extern "C" __attribute__((pure)) int _c_underscore(int);
__attribute__((pure)) int labelled(int) __asm__("__Zown_label");
extern thread_local int tls_value;
extern "C" thread_local int c_tls_value;
"""


def _entries(header: Path, target: str) -> set[tuple[object, ...]]:
    clang = shutil.which("clang++") or shutil.which("clang")
    if clang is None:
        pytest.skip("requires clang")
    command = [clang, f"--target={target}", "-std=c++20", "-fsyntax-only"]
    command += ["-Xclang", "-ast-dump=json", "-x", "c++", str(header)]
    run = subprocess.run(command, capture_output=True, text=True, check=True)
    return {tuple(entry) for entry in source_name_entries(json.loads(run.stdout))}


@pytest.mark.parametrize("target", ["arm64-apple-darwin23", "x86_64-apple-darwin23"])
def test_mach_o_and_elf_targets_record_the_same_names(
    tmp_path: Path, target: str
) -> None:
    header = tmp_path / "names.hpp"
    header.write_text(HEADER, encoding="utf-8")
    elf = _entries(header, "x86_64-pc-linux-gnu")
    assert any("_ZN4Base1gEi" in str(entry) for entry in elf)
    assert any("c_must" in str(entry) for entry in elf)
    assert _entries(header, target) == elf
