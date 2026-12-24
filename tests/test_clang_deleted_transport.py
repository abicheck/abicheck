# SPDX-License-Identifier: Apache-2.0
"""F8. One exported Itanium name can hide a direct-to-indirect transition."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compile_context import CompileContext
from abicheck.extract.headers.clang.cxx_deleted_transport import _candidates, _lowered
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump

_TRIPLE = 'target triple = "x86_64-pc-linux-gnu"\n'


def test_unambiguous_lowerings_only() -> None:
    declarations = """
declare i32 @accept(ptr noundef) #0
declare void @pass(i64)
declare void @narrow(i32)
declare void @other(i32)
declare void @pair(i32, i32)
declare void @memory(ptr byval(%struct.X) align 8)
declare void @hidden(ptr sret(%struct.X) align 4)
"""
    subjects = {"accept", "pass", "narrow", "pair", "memory", "hidden"}
    assert _lowered(_TRIPLE + declarations, subjects) == {
        "accept": "invisible reference",
        "pass": "direct i64",
        "narrow": "direct i32",
    }
    for target in (
        "",
        _TRIPLE.replace("x86_64", "aarch64"),
        _TRIPLE.replace("linux", "windows"),
        _TRIPLE + 'target datalayout = "e-p:32:32"\n',
    ):
        assert not _lowered(target + declarations, subjects)


def test_no_anchor_for_overload_or_pointer() -> None:
    record = {
        "kind": "CXXRecordDecl",
        "completeDefinition": True,
        "name": "Ticket",
        "inner": [
            {"kind": "CXXConstructorDecl", "explicitlyDeleted": True},
            {"kind": "FieldDecl", "type": {"qualType": "int"}},
        ],
    }
    fn = {
        "kind": "FunctionDecl",
        "name": "post",
        "mangledName": "_Z4post6Ticket",
        "inner": [{"kind": "ParmVarDecl", "type": {"qualType": "Ticket"}}],
    }
    ptr = {**fn, "inner": [{"kind": "ParmVarDecl", "type": {"qualType": "Ticket *"}}]}
    assert _candidates({"inner": [record, fn]}) == {"post": "_Z4post6Ticket"}
    wrapped = {
        **record,
        "inner": [
            {"kind": "CXXConstructorDecl", "explicitlyDeleted": True},
            {"kind": "FieldDecl", "type": {"qualType": "void *"}},
        ],
    }
    assert not _candidates({"inner": [wrapped, fn]})
    for other in (
        [fn, ptr],
        [ptr],
        [{**fn, "variadic": True}],
        [{**fn, "storageClass": "static"}],
        [{**fn, "name": "not.an.identifier"}],
    ):
        assert not _candidates({"inner": [record, *other]})


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not shutil.which("clang-19"),
    reason="Linux AMD64 Clang 19",
)
def test_abi_compat_transport_matches_compiled_definitions(tmp_path: Path) -> None:
    header = tmp_path / "api.h"
    header.write_text("""namespace api {
struct Token { Token(const Token&)=delete; int x; };
struct Plain { int x; };
int send(Token);
int inspect(const Token&);
int copy(Plain);
}
struct Packet { Packet(const Packet&)=delete; long x; };
int push(Packet);
int mix(int,Packet,int);
""")
    source = tmp_path / "provider.cpp"
    source.write_text("""#include "api.h"
int api::send(Token v){return v.x;}
int api::inspect(const Token& v){return v.x;}
int api::copy(Plain v){return v.x;}
int push(Packet p){return int(p.x);}
int mix(int a,Packet p,int b){return a+int(p.x)+b;}
""")
    samples = {}
    for version in ("3.8", "4.0", "5", "latest"):
        opts = ["-std=c++17", "-O2", "-g0", f"-fclang-abi-compat={version}"]
        cmd = ["clang-19", *opts, "-fPIC", str(source)]
        # Inspect definitions, never try to call a callee with the wrong ABI.
        ir = subprocess.check_output([*cmd, "-S", "-emit-llvm", "-o", "-"], text=True)
        old = version in {"3.8", "4.0"}
        for symbol, width in (
            ("_ZN3api4sendENS_5TokenE", "i32"),
            ("_Z4push6Packet", "i64"),
        ):
            (line,) = [
                s
                for s in ir.splitlines()
                if s.startswith("define ") and "@" + symbol + "(" in s
            ]
            assert line.partition("(" + (width if old else "ptr"))[1], line
        (mix,) = [
            s
            for s in ir.splitlines()
            if s.startswith("define ") and "@_Z3mixi6Packeti(" in s
        ]
        assert mix.split(", ")[1].startswith("i64 " if old else "ptr ")
        lib = tmp_path / ("lib-" + version + ".so")
        subprocess.run([*cmd, "-shared", "-s", "-o", lib], check=True)
        snap = run_dump(
            lib,
            "elf",
            [header],
            public_headers=[header],
            version=version,
            lang="c++",
            lang_explicit=True,
            frontend="clang",
            compile=CompileContext(
                gcc_options=" ".join(opts), gcc_path="clang-19", frontend="clang"
            ),
        )
        path = tmp_path / (version + ".json")
        save_snapshot(snap, path)
        samples[version] = load_snapshot(path)
    for a, b in (("3.8", "4.0"), ("5", "latest")):
        assert not compare(samples[a], samples[b]).changes
    for a, b in (("4.0", "5"), ("latest", "3.8")):
        result = compare(samples[a], samples[b])
        assert result.verdict == Verdict.BREAKING
        assert sorted((c.kind, c.symbol) for c in result.changes) == [
            (ChangeKind.CALLING_CONVENTION_CHANGED, "_Z3mixi6Packeti"),
            (ChangeKind.CALLING_CONVENTION_CHANGED, "_Z4push6Packet"),
            (ChangeKind.CALLING_CONVENTION_CHANGED, "_ZN3api4sendENS_5TokenE"),
        ]
    # Without the recorded lowering, the records' own call trait still differs.
    samples["latest"].ast_toolchain = {}
    result = compare(samples["3.8"], samples["latest"])
    assert {(c.kind, c.symbol) for c in result.changes} == {
        (ChangeKind.VALUE_ABI_TRAIT_CHANGED, symbol)
        for symbol in ("_Z3mixi6Packeti", "_Z4push6Packet", "_ZN3api4sendENS_5TokenE")
    }


def test_extended_record_calls_keep_pointer_positions_and_result() -> None:
    from abicheck.compare.deleted_argument import _different_transport
    from abicheck.extract.headers.clang.cxx_deleted_transport import _record_calls

    declarations = """
declare i32 @mix(ptr noundef, i64, i32 noundef)
declare void @result(ptr writable sret(%"struct.api::Ticket") align 4, i32 noundef)
declare i32 @wide([2 x i64])
declare i32 @indirect(ptr byval(%struct.S) align 4)
declare void @varargs(i32, ...)
"""
    names = {"mix", "result", "wide", "indirect", "varargs"}
    arm = _TRIPLE.replace("x86_64", "aarch64")
    assert _record_calls(arm + declarations, names) == {
        "aarch64:mix": "(ptr, i64, i32) -> i32",
        "aarch64:result": "(i32) -> sret",
        "aarch64:wide": "(i64x2) -> i32",
    }
    for triple in (
        arm.replace("linux", "windows"),
        arm + 'target datalayout = "e-p:32:32"\n',
        "",
    ):
        assert not _record_calls(triple + declarations, names)
    assert _different_transport("(i32) -> sret", "(i32) -> i32")
    assert _different_transport("(ptr, i32) -> void", "(i32, ptr) -> void")
    assert _different_transport("(ptr) -> i32", "(i64, i64) -> i32")
    for value in ("(unknown) -> i32", "(i64) -> i32", "bogus"):
        assert not _different_transport("(i32) -> i32", value)


def test_pointer_positions_with_variable_record_widths() -> None:
    from itertools import product

    from abicheck.compare.deleted_argument import _different_transport
    from abicheck.model.call_transport import RecordCall

    # Independent enumeration of all source slot sequences and expansions.
    # A direct record occupies one or two integer operands, a reference one ptr.
    for arity in range(1, 5):
        placements: dict[str, set[tuple[bool, ...]]] = {}
        for words in product((("ptr",), ("i64",), ("i64", "i64")), repeat=arity):
            args = tuple(op for group in words for op in group)
            shape = RecordCall(args, "i32").encode()
            placements.setdefault(shape, set()).add(tuple(g == ("ptr",) for g in words))
        for a, b in product(placements, repeat=2):
            assert _different_transport(a, b, arity) == placements[a].isdisjoint(
                placements[b]
            ), (a, b, arity)
