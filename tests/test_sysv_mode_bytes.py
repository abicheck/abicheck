# SPDX-License-Identifier: Apache-2.0
"""Check P3 × P6 against hardware and the Lean report table on stripped DSOs."""

from __future__ import annotations

import json
import os
from itertools import product
from pathlib import Path
from shutil import which
from subprocess import run

import pytest

from abiforge.run.c_abi_l2 import native_glibc_version
from tests._abicheck_subprocess import abicheck_command, abicheck_env
from tests._joint_return import REGISTERS, _link_facts, assembly, observe

_DF, _MMX = 16, 1024
_STATES = (0, _DF, _MMX, _DF | _MMX)
_NOP, _STD, _CLD, _EMMS = b"\x90", b"\xfd", b"\xfc", b"\x0f\x77"
_PXOR = b"\x0f\xef\xc0"
# Use raw bytes: an assembler can recode MOVQ with the opposite direction bit.
_REGISTER_FORMS = tuple(
    bytes((0x0F, opcode, modrm))
    for opcode in (0x6F, 0x7F, 0xEF)
    for modrm in range(0xC0, 0x100)
)
_INSTRUCTIONS = (*_REGISTER_FORMS, _NOP, _STD, _CLD, _EMMS)


def _step(before: int, instruction: bytes) -> int:
    if instruction == _NOP:
        return before
    if instruction == _STD:
        return before | _DF
    if instruction == _CLD:
        return before & ~_DF
    if instruction == _EMMS:
        return before & ~_MMX
    return before | _MMX


def _transition(before: int, after: int) -> bytes:
    # Write only the bits that must change. For each instruction and prefix
    # exactly one of the four requested results goes straight to RET.
    tail = b""
    if (before ^ after) & _DF:
        tail += _STD if after & _DF else _CLD
    if (before ^ after) & _MMX:
        tail += _PXOR if after & _MMX else _EMMS
    return tail


def _compile(path: Path, compiler: str, source: str, *flags: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    unit = path.with_suffix(".S")
    unit.write_text(source, encoding="utf-8")
    run([compiler, str(unit), *flags, "-o", str(path)], check=True, timeout=60)


def _matrix(
    tmp_path: Path, compiler: str
) -> tuple[dict[str, Path], dict[str, list[int]], list[str]]:
    main = [*(f"push %{r}" for r in REGISTERS), "sub $536,%rsp"]
    sources: dict[str, list[str]] = {
        key: [] for key in ("clean", "control", "old", "new", "peer")
    }
    masks: dict[str, list[int]] = {key: [] for key in sources}
    symbols = []
    for opcode, before, after in product(_INSTRUCTIONS, _STATES, _STATES):
        name = f"mode_{opcode.hex()}_{before}_{after}"
        symbols.append(name)
        # Seed the observation inside the leaf. Every call starts in legal
        # ABI state, including those testing an already-set DF or MMX mode.
        prefix = _transition(0, before)
        body = prefix + opcode
        suffix = _transition(_step(before, opcode), after)
        for side, code, expected in (
            ("clean", b"", 0),
            ("control", body + _EMMS + _CLD, 0),
            ("old", prefix, before),
            ("new", body + suffix, after),
            ("peer", _transition(0, after), after),
        ):
            data = (code + b"\xc3").ljust(16, _NOP)
            sources[side].append(assembly(name, ".byte " + ",".join(map(str, data))))
            masks[side].append(expected)
        # Record RFLAGS and FXSAVE tags, then restore the ABI before printf.
        main.extend(observe(name))
    libs = {}
    for side, source in sources.items():
        lib = tmp_path / side / "libmode.so"
        _compile(
            lib,
            compiler,
            "".join(source),
            "-shared",
            "-fPIC",
            "-s",
            "-Wl,-soname,libmode.so",
        )
        libs[side] = lib
    assert len({p.read_bytes() for p in libs.values()}) == len(libs)
    assert len({_link_facts(lib) for lib in libs.values()}) == 1
    main.extend(
        [
            "add $536,%rsp",
            *(f"pop %{r}" for r in reversed(REGISTERS)),
            "xor %eax,%eax",
            "ret",
        ]
    )
    probe = tmp_path / "probe"
    _compile(
        probe,
        compiler,
        assembly("main", "\n".join(main)) + '.section .rodata\nfmt: .asciz "%d\\n"\n',
        "-L",
        str(libs["clean"].parent),
        "-lmode",
        "-Wl,-z,now",
    )
    env = {k: v for k, v in os.environ.items() if k not in {"LD_PRELOAD", "LD_AUDIT"}}
    for side, lib in libs.items():
        result = run(
            [probe],
            env={**env, "LD_LIBRARY_PATH": str(lib.parent)},
            text=True,
            capture_output=True,
            check=True,
            timeout=30,
        )
        for name, actual, wanted in zip(
            symbols, result.stdout.split(), masks[side], strict=True
        ):
            assert int(actual) == wanted, (side, name)
    return libs, masks, symbols


def _reports() -> dict[tuple[int, int], tuple[str, ...]]:
    path = Path(__file__).resolve().parents[1] / "formal/fixtures/sysv_mode_bytes.tsv"
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        old, new, *fields = line.split("\t")
        pair = (int(old), int(new))
        assert pair not in rows
        if pair[1] & ~pair[0]:
            assert len(fields) == 5 and all(fields) and fields[1] == "entry"
        else:
            assert not fields
        rows[pair] = tuple(fields)
    assert set(rows) == set(product(_STATES, repeat=2))
    return rows


@pytest.mark.integration
@pytest.mark.skipif(not native_glibc_version(), reason="needs glibc SysV AMD64")
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_mode_bytes_and_cli_reports(tmp_path: Path, compiler: str) -> None:
    if not which(compiler):
        pytest.skip(f"{compiler} unavailable")
    assert len(set(_REGISTER_FORMS)) == 192
    table = _reports()
    libs, masks, symbols = _matrix(tmp_path, compiler)
    assert len(set(symbols)) == 196 * 16
    for old, new in (
        ("old", "new"),
        ("new", "old"),
        # The same "clean" caller guarantees, but different providers.
        ("clean", "control"),
        ("clean", "new"),
        # The same replacement as old → new, but no newly lost component.
        ("peer", "new"),
        # Require a positive observation for the repaired code as baseline.
        ("control", "new"),
    ):
        result = run(
            abicheck_command(
                "compare", libs[old], libs[new], "--depth", "binary", "-o", "json=-"
            ),
            cwd=tmp_path,
            env=abicheck_env(),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.stdout, result.stderr
        report = json.loads(result.stdout)
        expected = []
        for name, a, b in zip(symbols, masks[old], masks[new], strict=True):
            fields = table[a, b]
            if fields:
                expected.append(tuple(field.replace("entry", name) for field in fields))
        # A stripped binary without declarations cannot certify the full
        # interface even when every tested entry restored both components.
        if expected:
            assert report["verdict"] == "BREAKING"
            assert result.returncode == 4, result.stderr
        else:
            assert report["changes"] == []
            assert report["verdict"] == "UNCONFIRMED"
            assert result.returncode == 1, result.stderr
        actual = [
            (c["kind"], c["symbol"], c["old_value"], c["new_value"], c["description"])
            for c in report["changes"]
            if c["kind"] == "sysv_return_state_violated"
        ]
        assert len(actual) == len(expected), (
            old,
            new,
            sorted(set(expected) - set(actual))[:1],
        )
        for observed, wanted in zip(sorted(actual), sorted(expected), strict=True):
            assert observed == wanted, (old, new)
