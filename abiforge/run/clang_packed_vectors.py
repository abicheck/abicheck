# SPDX-License-Identifier: Apache-2.0
"""Check the packed-call projection separately from record layout changes."""

from __future__ import annotations

import re
from itertools import product
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING

from abiforge.checkers.abicheck import snapshot, verify_release_evidence
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import _run
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.clang_call_matrix import _instructions
from abiforge.run.clang_frontier import _elf, _provider

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

CAPS = (1, 2, 4, 8, 16, None)
ISA = ("-mno-avx", "-mavx", "-mavx512f")
PROFILES = tuple(product(CAPS, ISA))
_HEADER = """typedef float Wide __attribute__((vector_size(32)));
typedef float Huge __attribute__((vector_size(64)));
struct Wrap { Wide v; };
struct Prefix { int tag; double weight; };
#define MS __attribute__((ms_abi))
#define ARGS double a,double b,double c,double d,double e,double f,double g,struct Prefix p,Wide v
void pass(struct Wrap a);
struct Wrap give(const struct Wrap *p);
MS void indirect(struct Wrap a);
MS struct Wrap hidden(const struct Wrap *p);
MS float parts(Huge v);
MS Huge result(const Huge *p);
void tail(ARGS);
void wrapped(double,double,double,double,double,double,double,struct Prefix,struct Wrap);
union Mask { Wide v; float lanes[8]; };
void mixed(union Mask u);
union Mask mixed_result(const union Mask *p);
union Integer { Wide v; int code; };
void control(union Integer a);"""
_BODY = """static volatile Wide sink;
void pass(struct Wrap a){sink=a.v;}
struct Wrap give(const struct Wrap *p){return *p;}
MS void indirect(struct Wrap a){sink=a.v;}
MS struct Wrap hidden(const struct Wrap *p){return *p;}
MS float parts(Huge v){return v[0]+v[4]+v[8]+v[12];}
MS Huge result(const Huge *p){return *p;}
void tail(ARGS){sink=v;}
void wrapped(double a,double b,double c,double d,double e,double f,double g,
             struct Prefix p,struct Wrap w){sink=w.v;}
void mixed(union Mask u){sink=u.v;}
union Mask mixed_result(const union Mask *p){return *p;}
void control(union Integer a){sink=a.v;}"""


def representative(i: int) -> int:
    cap, isa = PROFILES[i]
    return (0 if cap and cap < 8 else 9) + ISA.index(isa)


def _locations(i: int) -> dict[str, str]:
    cap, isa = PROFILES[i]
    width = (16, 32, 64)[ISA.index(isa)]
    register = "256-bit vector register"
    return {
        "pass": register if width >= 32 else "stack",
        "give": register + "s" if width >= 32 else "hidden result pointer",
        "wrapped": register if width >= 32 and cap and cap < 8 else "stack",
        "mixed": "Mask: 0/1 in memory" if width >= 32 else "Mask: 1/1 in memory",
        "mixed_result": "registers" if width >= 32 else "hidden result pointer",
        "parts": str(64 // width),
        "result": f"{8 * width}-bit vector registers",
        "tail": register if width >= 32 and cap and cap < 8 else "stack",
    }


def _witness(ir: str, asm: str, index: int) -> None:
    cap, isa = PROFILES[index]
    packed = bool(cap and cap < 8)
    avx = isa != "-mno-avx"
    signatures = {
        name: line for line, name in re.findall(r"^(define .*?@(\w+)\(.*)$", ir, re.M)
    }
    expected = {
        "pass": "@pass(<8 x float>" if avx else "byval(%struct.Wrap)",
        "give": "<8 x float> @give(" if avx else "sret(%struct.Wrap)",
        "control": "byval(%union.Integer)",
        "mixed": "@mixed(<4 x double>" if avx else "byval(%union.Mask)",
        "mixed_result": "<4 x double> @mixed_result(" if avx else "sret(%union.Mask)",
        "hidden": "sret(%struct.Wrap)",
        "indirect": "win64cc void @indirect(ptr noundef %0)",
        "tail": "byval(%struct.Prefix)" if packed else "i32 %7, double %8",
    }
    for name, pattern in expected.items():
        if pattern not in signatures[name]:
            raise ValueError(f"{index}: unexpected {signatures[name]}")
    for name in ("tail", "wrapped"):
        tail = _instructions(asm, name)
        if avx and packed:
            if "%ymm7, sink(" not in tail:
                raise ValueError(f"{index} {name}: missing YMM7")
        elif not re.search(r"\d+\(%r[bs]p\), %[xy]mm", tail):
            raise ValueError(f"{index} {name}: missing stack vector")
    parts = set(re.findall(r"\(%(\w+)\)", _instructions(asm, "parts")))
    results = set(re.findall(r"\(%rcx\), %(\w+)", _instructions(asm, "result")))
    bank, count = (("xmm", 4), ("ymm", 2), ("zmm", 1))[ISA.index(isa)]
    if parts != set(("rcx", "rdx", "r8", "r9")[:count]) or results != {
        f"{bank}{n}" for n in range(count)
    }:
        raise ValueError(f"{index}: unexpected ms_abi transport {parts} {results}")


def _build(root: Path, cc: str, index: int, frontend: str) -> AbiSnapshot:
    cap, isa = PROFILES[index]
    flags = [f"-fpack-struct={cap}", isa] if cap else [isa]
    cmd = _provider(root, cc, _HEADER, _BODY, flags, False, "old")
    _run([*cmd, "-shared", "-nostdlib", "-s", "-o", "lib.so"], root)
    _elf(root, 64)
    exports = {
        line.split()[-1]
        for line in _run(["nm", "-D", "--defined-only", "lib.so"], root).splitlines()
        if line.split()
    }
    if exports != set(_locations(index)) | {"indirect", "hidden", "control"}:
        raise ValueError(f"{index}: unexpected exports {exports}")
    _witness(
        _run([*cmd, "-O0", "-S", "-emit-llvm", "-o", "-"], root),
        _run([*cmd, "-S", "-o", "-"], root),
        index,
    )
    snap = snapshot(
        root / "lib.so",
        [root / "api.h"],
        version=str(index),
        is_cxx=False,
        backend=frontend,
        gcc_options=" ".join(flags),
        compiler=cc,
        public_dump=True,
    )
    verify_release_evidence(snap, frontend)
    return snap


def audit(root: Path, frontend: str, *, full: bool = False) -> dict[str, int]:
    """Use one provider per profile in both roles. Never execute AVX instructions."""
    cc = which("clang-19")
    if not cc:
        raise ValueError("Clang 19 required")
    check_target(
        _run([cc, "--version"], root).splitlines()[0],
        _run([cc, "-dumpmachine"], root).strip(),
    )
    ids = [i for i in range(len(PROFILES)) if full or representative(i) == i]
    builds = {i: _build(root / str(i), cc, i, frontend) for i in ids}
    # Only the calling convention projection is eligible for reduction.
    # Other diagnostics, including the alignment of Wrap, must stay visible.
    projected = {}
    changes = transitions = 0
    for i, j in product(ids, repeat=2):
        row = _judge(builds[i], builds[j])
        left, right = _locations(i), _locations(j)
        expected = sorted((s, left[s], right[s]) for s in left if left[s] != right[s])
        actual = sorted(
            (v[1], v[4], v[5])
            for v in row["findings"]
            if v[0] == "CALLING_CONVENTION_CHANGED"
        )
        if expected != actual or (expected and row["verdict"] != "BREAKING"):
            raise ValueError(f"{frontend} {i}->{j}: expected {expected}, got {row}")
        if i == j and (row["verdict"] != "NO_CHANGE" or row["findings"]):
            raise ValueError(f"{frontend} {i}: unexpected self change {row}")
        key = (representative(i), representative(j))
        if projected.setdefault(key, actual) != actual:
            raise ValueError(f"{frontend} {i}->{j}: call evidence differs from {key}")
        if PROFILES[i][0] != PROFILES[j][0] and not any(
            f[:2] == ["TYPE_ALIGNMENT_CHANGED", "Wrap"] for f in row["findings"]
        ):
            raise ValueError(f"{frontend} {i}->{j}: missing alignment change {row}")
        changes += len(actual)
        transitions += bool(actual)
    return {
        "pairs": len(ids) ** 2,
        "call_changes": transitions,
        "changed_exports": changes,
    }
