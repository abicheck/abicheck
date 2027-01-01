# SPDX-License-Identifier: Apache-2.0
"""A stripped Mach-O build must carry neither DWARF nor a debug map."""

import subprocess
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from abiforge.run import harness


@pytest.mark.parametrize("leftover", [True, False])
def test_strip_and_verify_a_runtime_archive_debug_map(
    monkeypatch: pytest.MonkeyPatch, leftover: bool
) -> None:
    calls = []

    def run(cmd: list[str], **kw: object) -> CompletedProcess[str]:
        calls.append(cmd)
        out = "cmd LC_SYMTAB\nnsyms 2" if cmd[0] == "otool" else "T _entry"
        if cmd[0] == "nm" and (leftover or len(calls) == 2):
            out += "\n00 OSO libemutls_w.a(emutls_s.o)"
        return CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(harness, "object_format", lambda: "macho")
    monkeypatch.setattr(subprocess, "run", run)
    if leftover:
        with pytest.raises(harness.CompileError, match="libemutls_w"):
            harness.strip_debug(Path("lib.dylib"))
    else:
        harness.strip_debug(Path("lib.dylib"))
    assert calls[2] == ["strip", "-S", "lib.dylib"]
    assert [c[0] for c in calls] == ["otool", "nm", "strip", "otool", "nm"]


@pytest.mark.parametrize("count", [0, 1])
def test_only_a_proven_empty_table_needs_no_nm_listing(
    monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    def run(cmd: list[str], **kw: object) -> CompletedProcess[str]:
        out = (
            f"cmd LC_SYMTAB\nnsyms {count}\nsectname __debug_info\n"
            if cmd[0] == "otool"
            else ""
        )
        return CompletedProcess(cmd, 0, out, "")

    monkeypatch.setattr(harness, "object_format", lambda: "macho")
    monkeypatch.setattr(subprocess, "run", run)
    if count:
        with pytest.raises(harness.CompileError, match="printed no symbol table"):
            harness.debug_sections(Path("lib.dylib"))
    else:
        assert harness.debug_sections(Path("lib.dylib")) == ["__debug_info"]
