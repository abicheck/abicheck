"""A RISK verdict is licensed only by a binary fact the oracle confirms (WS-6 A2.11).

The oracle is ``objdump -d``: a lost canary is a function that stops calling
``__stack_chk_fail``, read from the disassembly, not from the dynamic symbol
table that ``abiforge.run.binfacts`` reads. The shapes differ in optimisation
level and in ``-fstack-protector-strong``; a dead local array keeps a canary
only at ``-O0`` (where gcc keeps the frame), so the lost-canary fact follows
from the flags, and the test checks both directions.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abiforge.model.config import default_config
from abiforge.model.expect import BinaryLicence, Expectation
from abiforge.operators import OPERATORS
from abiforge.run.binfacts import (
    STACK_CHK_FAIL,
    binary_facts,
    library_format,
    undefined_symbols,
)
from abiforge.run.toolchains import toolchain

_TOOLS_MISSING = shutil.which("gcc") is None or shutil.which("objdump") is None
requires_compiler = pytest.mark.skipif(_TOOLS_MISSING, reason="needs gcc and objdump")

# A local array the optimiser deletes at -O1 and above: the frame needs no
# canary there, and keeps one at -O0.
SOURCE = """\
#include <string.h>
int shape(int n) {
    char buf[16];
    memset(buf, 0, sizeof buf);
    return n + 1;
}
int keep(int n) {
    char buf[16];
    memset(buf, n, sizeof buf);
    return buf[n & 15];
}
"""

OPT_LEVELS = ("-O0", "-O1", "-O2", "-O3", "-Os")
PROTECTORS = ("-fstack-protector-strong", "-fno-stack-protector")


def _build(tmp: Path, name: str, opt: str, protector: str) -> Path:
    src = tmp / f"{name}.c"
    src.write_text(SOURCE, encoding="utf-8")
    lib = tmp / f"lib{name}.so"
    subprocess.run(
        ["gcc", "-shared", "-fPIC", opt, protector, str(src), "-o", str(lib)],
        check=True,
        capture_output=True,
    )
    return lib


#: One disassembly line's call to the protector's check. Accepts the spellings
#: the disassemblers in use print for it: a named target (ELF ``<...@plt>``,
#: a Mach-O ``$stub`` or the bare C symbol) or the Mach-O stub annotation
#: ``; symbol stub for: ___stack_chk_fail``. x86 spells the call ``call``,
#: AArch64 ``bl``. A line with no call, or a call to another symbol, never matches.
_CANARY_CALL = re.compile(
    r"\b(?:call\w*|bl)\b.*?"
    r"(?:<_*__stack_chk_fail(?:@plt|\$stub)?>|symbol stub for:\s+_*__stack_chk_fail\b)"
)


def canary_call_lines(disassembly: str) -> list[str]:
    """The disassembly lines that call the protector's check (pure; tested on Linux)."""
    return [line for line in disassembly.splitlines() if _CANARY_CALL.search(line)]


def _disassembly(lib: Path) -> str:
    """The library's code, from the disassembler that names stub calls for its format.

    Mach-O: ``otool -tV`` annotates each stub call with ``; symbol stub for:``;
    plain ``objdump -d`` prints the bare address. ELF: GNU ``objdump -d`` names
    the ``@plt`` target.
    """
    if library_format(lib) == "macho":
        argv = ["otool", "-tV", str(lib)]
    else:
        argv = ["objdump", "-d", str(lib)]
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def _calls_canary(lib: Path) -> bool:
    """Oracle: does any function's disassembly call the protector's check?"""
    return bool(canary_call_lines(_disassembly(lib)))


def _supported(*libs: Path) -> None:
    """Skip when a built library is not ELF or Mach-O (MinGW builds PE)."""
    for lib in libs:
        if library_format(lib) not in ("elf", "macho"):
            pytest.skip(f"{library_format(lib)} libraries are not read by the oracle")


@pytest.mark.integration
@requires_compiler
@pytest.mark.parametrize("opt", OPT_LEVELS)
@pytest.mark.parametrize("protector", PROTECTORS)
def test_nm_fact_agrees_with_the_disassembly_oracle(tmp_path, opt, protector) -> None:
    """Each shape's imported-canary bit is the one the disassembly shows."""
    lib = _build(tmp_path, "a", opt, protector)
    _supported(lib)
    imported = STACK_CHK_FAIL in undefined_symbols(lib)
    calls = canary_call_lines(_disassembly(lib))
    # On a mismatch, show the disassembly lines that mention the check, so a
    # disassembler spelling we have not seen is visible in the failure itself.
    mentions = [ln for ln in _disassembly(lib).splitlines() if "stack_chk" in ln][:10]
    assert imported is bool(calls), (imported, calls, mentions)


@pytest.mark.integration
@requires_compiler
@pytest.mark.parametrize("opt", OPT_LEVELS)
@pytest.mark.parametrize("protector", PROTECTORS)
def test_dropped_fact_follows_from_the_flags(tmp_path, opt, protector) -> None:
    """A -O0 build keeps the canary of a protected frame; an optimised one may lose it.

    The rebuild pair is -O0 (old) against this shape (new), both with the same
    protector. The fact holds exactly when the protector is on and the
    optimiser removed the canary-checking frame.
    """
    old = _build(tmp_path, "old", "-O0", protector)
    new = _build(tmp_path, "new", opt, protector)
    _supported(old, new)
    fact = binary_facts(old, new)["stack_chk_fail_dropped"]
    if protector == "-fno-stack-protector":
        assert fact is False
    elif opt == "-O0":
        assert fact is False  # same frame on both sides: nothing dropped
    else:
        assert fact is (_calls_canary(old) and not _calls_canary(new))


def test_licence_raises_the_ceiling_only_when_confirmed() -> None:
    lic = BinaryLicence("stack_chk_fail_dropped", "COMPATIBLE_WITH_RISK")
    strict = Expectation(verdict_max="COMPATIBLE")
    assert lic.apply(strict, {"stack_chk_fail_dropped": True}).verdict_max == (
        "COMPATIBLE_WITH_RISK"
    )
    # Not confirmed: the strict ceiling stands, so a RISK here is a false positive.
    assert lic.apply(strict, {"stack_chk_fail_dropped": False}) is strict
    assert lic.apply(strict, {}) is strict


def test_licence_never_lowers_a_wider_ceiling() -> None:
    lic = BinaryLicence("stack_chk_fail_dropped", "COMPATIBLE_WITH_RISK")
    wider = Expectation(verdict_max="API_BREAK")
    assert lic.apply(wider, {"stack_chk_fail_dropped": True}).verdict_max == "API_BREAK"


def test_rebuild_optimized_expects_risk_only_with_the_confirmed_fact() -> None:
    op = next(o for o in OPERATORS if o.name == "rebuild_optimized")
    base = default_config("c", toolchain("gcc", 13))
    stripped = base.with_(evidence="headers", stripped=True)
    assert op.expect(stripped, {}).verdict_max == "COMPATIBLE"
    confirmed = op.expect(stripped, {"stack_chk_fail_dropped": True})
    assert confirmed.verdict_max == "COMPATIBLE_WITH_RISK"
    assert confirmed.observable is True


_ALIGN_LICENCE = BinaryLicence(
    "exported_object_less_aligned", "COMPATIBLE", side_effect=True
)


def test_only_a_side_effect_licence_covers_an_unobservable_edit() -> None:
    hidden = Expectation(verdict_max="NO_CHANGE", observable=False)
    own = BinaryLicence("exported_object_less_aligned", "COMPATIBLE")
    fact = {"exported_object_less_aligned": True}
    assert own.apply(hidden, fact) is hidden
    assert _ALIGN_LICENCE.apply(hidden, fact).verdict_max == "COMPATIBLE"
    assert _ALIGN_LICENCE.apply(hidden, {}) is hidden


@requires_compiler
@pytest.mark.skipif(sys.platform != "linux", reason="reads an ELF symbol table")
@pytest.mark.parametrize(
    ("before", "after"), [(64, 4), (32, 8), (16, 16), (8, 32), (4, 4)]
)
def test_the_alignment_fact_is_the_one_the_source_asks_for(
    tmp_path: Path, before: int, after: int
) -> None:
    """An exported object's address is a multiple of what the source requires, and
    the padding object before it makes it no multiple of twice that."""
    libs = []
    for name, align in (("old", before), ("new", after)):
        src = tmp_path / f"{name}.s"
        src.write_text(
            ".data\n.balign 4096\n"
            f".skip {align}\n"
            ".globl obj\n.type obj, @object\n.size obj, 4\nobj: .long 1\n"
            '.section .note.GNU-stack,"",@progbits\n',
            encoding="utf-8",
        )
        lib = tmp_path / f"lib{name}.so"
        subprocess.run(
            ["gcc", "-shared", "-nostdlib", str(src), "-o", str(lib)],
            check=True,
            capture_output=True,
        )
        libs.append(lib)
    fact = binary_facts(*libs).get("exported_object_less_aligned", False)
    assert fact is (after < before)
