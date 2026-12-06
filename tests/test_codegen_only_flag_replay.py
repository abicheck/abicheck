"""A GCC codegen-only flag is recorded but never replayed into a clang parse.

Bug class (2026-12-05): ``-mveclibabi=svml`` from a GCC compile database was
captured as a target-machine ``-m`` flag and replayed into castxml (L2/L3) and
clang (L4), and read back from ``DW_AT_producer`` into the header parse,
all of which reject it as an unknown argument, so the whole parse of a GCC
build failed. The flag picks a vector math library and changes no
declaration, so the parse must go on without it, while ISA ``-m`` flags (which
define feature macros a header reads) keep being replayed.

The oracle is the real clang driver: every flag the two replay paths emit
must be one clang accepts, and every dropped flag must be one it rejects.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

from abicheck.buildsource.build_evidence import CompileUnit
from abicheck.buildsource.header_compile_context import _context_flags
from abicheck.buildsource.source_extractors.compile_invocation import (
    replayed_tokens_for,
)
from abicheck.extract.binary_dialect import parse_producer_dialect

_REPLAYED = ("-mavx2", "-msse4.2", "-mno-avx", "-mfpmath=sse", "-march=x86-64")
_DROPPED = ("-mveclibabi=svml", "-mveclibabi=acml")


def _cu(flags: list[str]) -> CompileUnit:
    return CompileUnit(
        id="cu://x",
        source="x.c",
        directory="",
        target_id="",
        compiler="gcc",
        language="C",
        standard="",
        defines={},
        undefines=[],
        include_paths=[],
        system_include_paths=[],
        abi_relevant_flags=flags,
    )


@pytest.mark.parametrize("flag", _REPLAYED + _DROPPED)
def test_both_replay_paths_agree_on_each_flag(flag: str) -> None:
    cu = _cu(["-fPIC", flag])
    expected = ["-fPIC"] + ([flag] if flag in _REPLAYED else [])
    assert _context_flags(cu) == expected
    assert replayed_tokens_for(cu, compiler_binary="gcc") == expected
    producer = f"GNU C17 13.3.0 -mtune=generic {flag} -O0 -std=c17"
    machine = parse_producer_dialect(producer, e_machine="EM_X86_64").machine_flags
    assert (flag in machine) == (flag in _REPLAYED)


@pytest.mark.integration
@pytest.mark.parametrize("flag", _REPLAYED + _DROPPED)
def test_the_split_matches_what_clang_accepts(flag: str, tmp_path) -> None:
    clang = shutil.which("clang")
    if clang is None:
        pytest.skip("clang not installed")
    src = tmp_path / "x.c"
    src.write_text("int x;\n")
    rc = subprocess.run(
        [clang, "--target=x86_64-linux-gnu", "-fsyntax-only", flag, str(src)],
        capture_output=True,
        check=False,
    ).returncode
    assert (rc == 0) == (flag in _REPLAYED)
