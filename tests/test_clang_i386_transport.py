# SPDX-License-Identifier: Apache-2.0
"""F8. Check Linux i386 return lowering and default stack cleanup."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compile_context import CompileContext
from abicheck.extract.headers.clang.i386_transport import _observations
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump


def test_skip_unknown_or_ambiguous_transports() -> None:
    triple = 'target triple = "i386-pc-linux-gnu"\n'
    declarations = """
declare x86_stdcallcc i32 @ok(i32 noundef) #0
declare i32 @unknown(i32)
declare i32 @empty()
declare i32 @varargs(i32, ...)
declare i32 @pointer(ptr byval(%struct.T) align 4)
declare x86_fastcallcc i32 @fast(i32 inreg)
declare void @other(ptr sret(%union.X) align 4, i32)
"""
    names = {"ok", "empty", "varargs", "pointer", "fast", "other"}
    assert _observations(triple + declarations, names) == {"ok": "stdcall i32"}
    for target in (
        "",
        triple.replace("linux", "windows"),
        triple.replace("i386", "x86_64"),
    ):
        assert not _observations(target + declarations, names)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not shutil.which("clang-19"),
    reason="Linux x86 with Clang 19 required",
)
def test_i386_calls_survive_snapshot_roundtrip(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("""struct Small {int n;};
struct Small make(int);
int add(int,int);
int __attribute__((cdecl,regparm(0))) fixed(int);
void put(void*);
int variadic(int, ...);
""")
    source = tmp_path / "lib.c"
    source.write_text("""#include "api.h"
struct Small make(int n){return (struct Small){n};}
int add(int a,int b){return a+b;}
int fixed(int x){return x;}
void put(void*p){}
int variadic(int x,...){return x;}
""")
    samples = {}
    for label, flag in (
        ("base", "-fpcc-struct-return"),
        ("reg", "-freg-struct-return"),
        ("stack", "-mrtd"),
        ("args", "-mregparm=1"),
    ):
        lib = tmp_path / (label + ".so")
        flags = ["--target=i386-linux-gnu", "-std=c17", "-O2", "-g0", flag]
        subprocess.run(
            [
                "clang-19",
                *flags,
                "-shared",
                "-fPIC",
                "-nostdlib",
                "-s",
                str(source),
                "-o",
                str(lib),
            ],
            check=True,
        )
        snap = run_dump(
            lib,
            "elf",
            [header],
            public_headers=[header],
            version=label,
            lang="c",
            lang_explicit=True,
            frontend="clang",
            compile=CompileContext(
                gcc_options=" ".join(flags), gcc_path="clang-19", frontend="clang"
            ),
        )
        path = tmp_path / (label + ".json")
        save_snapshot(snap, path)
        samples[label] = load_snapshot(path)
    base = samples["base"]
    assert not compare(base, base).changes
    for label, names in (
        ("reg", ["make"]),
        ("stack", ["add", "make", "put"]),
        ("args", ["add", "put"]),
    ):
        changed = samples[label]
        for old, new in ((base, changed), (changed, base)):
            result = compare(old, new)
            assert result.verdict == Verdict.BREAKING
            assert sorted((c.kind, c.symbol) for c in result.changes) == [
                (ChangeKind.CALLING_CONVENTION_CHANGED, name) for name in names
            ]
    samples["reg"].ast_toolchain = {}
    assert not compare(base, samples["reg"]).changes


def test_regparm_is_measured_per_function() -> None:
    declarations = """
declare x86_stdcallcc void @put(i32 inreg noundef)
declare x86_stdcallcc ptr @address(ptr inreg noundef, i32 noundef)
declare i32 @gap(i32, i32 inreg)
declare i32 @four(i32 inreg, i32 inreg, i32 inreg, i32 inreg)
declare void @empty()
"""
    assert _observations(
        'target triple = "i386-pc-linux-gnu"\n' + declarations,
        {"put", "address", "gap", "four", "empty"},
    ) == {
        "put": "cdecl void regparm(1)",
        "address": "stdcall ptr regparm(1)",
    }


def test_stored_call_formats_roundtrip() -> None:
    from abicheck.model.call_transport import I386Call, RecordCall

    for recorded in ("cdecl sret", "stdcall ptr regparm(2)", "cdecl i32 regparm(3)"):
        call = I386Call.decode(recorded)
        assert call and call.encode() == recorded
    for invalid in ("cdecl i32 regparm(4)", "fastcall i32", "cdecl ptr trailing"):
        assert I386Call.decode(invalid) is None
    for recorded in ("() -> sret", "(ptr, i32, i64x2) -> i64"):
        image = RecordCall.decode(recorded)
        assert image and image.encode() == recorded
