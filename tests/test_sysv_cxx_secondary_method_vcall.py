# SPDX-License-Identifier: Apache-2.0
"""Replay one ordinary virtual method whose vcall word changes in place."""

from __future__ import annotations

import csv
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.elf_metadata import parse_elf_metadata
from abiforge.model import sysv_cxx_method_vcall as method
from abiforge.model.sysv_cxx_vtt_lifetime import direction
from abiforge.run.c_abi_l2 import _cli
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

SRC = Path(__file__).parent / "data/secondary_method_vcall"
FIXTURES = SRC.parents[2] / "formal/fixtures"


def _native(*args: str | Path) -> str:
    return subprocess.check_output(args, text=True, timeout=30)


def _schedule(compact: bool = False) -> list[list[str]]:
    suffix = "_basis" if compact else ""
    with (FIXTURES / f"sysv_cxx_secondary_method_vcall{suffix}.csv").open() as stream:
        return list(csv.reader(stream))


def _provider(
    path: Path, compiler: str, assembly: str, adjusted: bool, *, relink: bool = False
) -> Path:
    path.mkdir()
    section, tail = assembly.split("_ZTV1D:\n", 1)
    lines = tail.splitlines(keepends=True)
    words = [line.split() for line in lines[:13]]
    assert words == [
        [".quad", value]
        for value in (
            "16",
            "0",
            "_ZTI1D",
            "_ZN1DD1Ev",
            "_ZN1DD0Ev",
            "_ZN1D5tokenEv",
            "-16",
            "-16",
            "-16",
            "_ZTI1D",
            method.THUNK,
            "_ZTv0_n32_N1DD1Ev",
            "_ZTv0_n32_N1DD0Ev",
        )
    ]
    lines[method.WORD_OFFSET // 8] = f"\t.quad\t{method.word(adjusted)}\n"
    unit, library = path / "provider.s", path / "libpilot.so"
    unit.write_text(section + "_ZTV1D:\n" + "".join(lines), encoding="utf-8")
    flags = ["-Wl,-Bsymbolic-functions"] if relink else []
    _native(compiler, "-shared", unit, *flags, "-o", library)
    _native("strip", "--strip-all", library)
    shutil.copyfile(SRC / "api.h", path / "api.h")
    return path


def _check_snapshot_gap(old: Path, adjusted: Path, strict: Path, root: Path) -> None:
    snapshots = []
    for provider in (old, adjusted):
        snapshot = provider / "abi.json"
        _cli(
            "dump",
            provider / "libpilot.so",
            "-H",
            provider / "api.h",
            "--set",
            "compile.lang=c++",
            "--set",
            "compile.frontend=clang",
            "-o",
            snapshot,
        )
        snapshots.append(snapshot)
    old_document = json.loads(snapshots[0].read_text())
    facts = old_document["sections"]["binary"]["extensions"]
    assert facts.pop("abicheck.elf_secondary_method_vcalls") == {
        "_ZTV1D": {str(method.ADDRESS_POINT): [method.THUNK, method.ADDRESS_POINT, -16]}
    }
    assert facts.pop("abicheck.elf_secondary_verified_vcall_tops") == {
        "_ZTV1D": {"80": -16}
    }
    legacy, report = root / "legacy.json", root / "stored.json"
    legacy.write_text(json.dumps(old_document), encoding="utf-8")
    for baseline, expected in ((snapshots[0], 4), (legacy, 1)):
        _cli(
            "compare",
            baseline,
            snapshots[1],
            "--depth",
            "headers",
            "--config",
            strict,
            "-o",
            f"json={report}",
            expected=expected,
        )
        result = json.loads(report.read_text())
        if expected == 4:
            assert result["verdict"] == "BREAKING"
            assert result["analysis_assurance"]["status"] == "complete"
            assert result["changes"][0]["kind"] == "vtable_thunk_offset_changed"
        else:
            assert result["analysis_assurance"]["status"] == "partial"
            assert result["verdict"] == "NO_CHANGE"
            detector = next(d for d in result["detectors"] if d["name"] == "elf_layout")
            (reason,) = detector["declined"]
            assert reason["entity"] == "_ZTV1D"
            assert "could not be matched" in reason["reason"]


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux x86-64 SysV / Itanium C++ ABI fixture",
)
def test_secondary_method_vcall_native_replay(tmp_path: Path):
    if not all(
        shutil.which(tool)
        for tool in ("g++", "clang++", "nm", "objdump", "readelf", "strip")
    ):
        pytest.skip("method vcall replay needs GCC, Clang and binutils")
    full, basis = _schedule(), _schedule(compact=True)
    assert len(full) == 4 and len(basis) == 3
    assert {tuple(row) for row in basis} <= {tuple(row) for row in full}
    assert len({row[2] for row in basis}) == 3
    assert {tuple(row[:2]) for row in full} == {
        ("0", "0"),
        ("0", "1"),
        ("1", "0"),
        ("1", "1"),
    }

    strict = tmp_path / "strict.yml"
    strict.write_text("assurance:\n  require_complete: true\n", encoding="utf-8")
    client = None
    summary = {}
    for compiler in ("g++", "clang++"):
        folder = tmp_path / compiler
        folder.mkdir()
        asm = folder / "provider.s"
        _native(
            compiler,
            "-fPIC",
            "-fvisibility-inlines-hidden",
            "-O0",
            "-S",
            SRC / "provider.cc",
            "-o",
            asm,
        )
        source = asm.read_text()
        old = _provider(folder / "released", compiler, source, False)
        control = _provider(folder / "relinked", compiler, source, False, relink=True)
        edited = _provider(folder / "adjusted", compiler, source, True)
        if client is None:
            client = compile_frozen_client(
                old,
                "client",
                (SRC / "client.cc").read_text(),
                extra_flags=("-I", str(SRC)),
            )
        assert "[./libpilot.so]" in _native("readelf", "-d", client)
        responses, exports = [], []
        for provider in (old, control, edited):
            lib = provider / "libpilot.so"
            edited_word = provider == edited
            exports.append(
                set(_native("nm", "-D", "--defined-only", "-j", lib).splitlines())
            )
            address = next(
                int(fields[0], 16)
                for line in _native("nm", "-D", "--defined-only", lib).splitlines()
                if (fields := line.split())[-1] == "_ZTV1D"
            )
            first = address + method.WORD_OFFSET
            word = method.word(edited_word).to_bytes(8, "little", signed=True).hex()
            assert word[:8] + " " + word[8:] in _native(
                "objdump",
                "-s",
                f"--start-address={first}",
                f"--stop-address={first + 8}",
                lib,
            )
            facts = parse_elf_metadata(lib)
            assert facts.secondary_method_vcalls == {
                "_ZTV1D": {
                    str(method.ADDRESS_POINT): (
                        method.THUNK,
                        method.ADDRESS_POINT,
                        method.word(edited_word),
                    )
                }
            }
            (token,) = observe_frozen_client(client, provider)
            assert token == method.observe(edited_word)
            responses.append(token)
        assert exports[0] == exports[1] == exports[2]
        assert method.THUNK in exports[0]

        results = []
        for before, after, label, old_token, new_token in full:
            left, right = int(before), int(after)
            changed = left != right
            verified = compiler == "g++" and (left, right) == (0, 1)
            declined = changed and not verified
            assert direction(bool(left), bool(right)) == label
            assert [responses[left * 2], responses[right * 2]] == [
                int(old_token),
                int(new_token),
            ]
            result = compare_stripped_cxx(
                (old, edited)[left],
                (control, edited)[right],
                folder,
                headers=True,
                expected=4 if verified else int(declined),
                config=strict,
            )
            assert result["verdict"] == ("BREAKING" if verified else "NO_CHANGE")
            if verified:
                (finding,) = result["changes"]
                assert finding["kind"] == "vtable_thunk_offset_changed"
                assert finding["symbol"] == method.THUNK
                assert finding["old_value"] == "-16" and finding["new_value"] == "8"
            else:
                assert not result["changes"]
            assurance = result["analysis_assurance"]
            assert assurance["status"] == ("partial" if declined else "complete")
            notes = next(
                (
                    d["declined"]
                    for d in result["detectors"]
                    if d["name"] == "elf_layout"
                ),
                [],
            )
            assert len(notes) == int(declined)
            if declined:
                assert (
                    "Secondary virtual method compatibility remains unverified."
                    in " ".join(assurance["notes"])
                )
                assert notes[0]["entity"] == "_ZTV1D"
                assert (
                    f"slot at byte offset 80: vcall word at byte offset 56 changed from "
                    f"{method.word(bool(left)):+d} to {method.word(bool(right)):+d}"
                ) in notes[0]["reason"]
            results.append(
                {
                    "pair": before + after,
                    "direction": label,
                    "trace": [responses[left * 2], responses[right * 2]],
                    "l2": result["verdict"],
                    "assurance": assurance["status"],
                    "declined": notes,
                    "findings": result["changes"],
                }
            )
        if compiler == "g++":
            binary = compare_stripped_cxx(
                old, edited, folder, headers=False, expected=4
            )
            assert binary["changes"][0]["kind"] == "vtable_thunk_offset_changed"
            _check_snapshot_gap(old, edited, strict, folder)
        summary[compiler] = results
    (tmp_path / "secondary-method-vcall-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
