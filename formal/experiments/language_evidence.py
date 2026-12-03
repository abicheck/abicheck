"""Score binary, DWARF and stripped-with-header snapshots for the language fragments."""

from __future__ import annotations

import argparse
import csv
import json
import platform
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import replace
from functools import cache
from itertools import product
from pathlib import Path

from abiforge import coverage
from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.config import default_config
from abiforge.model.exact import Bits, Bytes, ExactRow, FindingAssertion, FindingScope
from abiforge.operators import OP_BY_NAME, matrix
from abiforge.run.cells import CellContext, run_cell
from abiforge.run.toolchains import newest
from formal.experiments.language_scenarios import QUAL, REF, TABLE

LANES = ("binary", "dwarf", "headers.stripped")
OPERATORS = {
    ("param", 0, 1): "param_pointee_const_added",
    ("param", 1, 2): "param_pointee_const_to_volatile",
    ("return", 0, 1): "return_pointee_const_added",
    ("return", 1, 0): "return_pointee_const_removed",
}
QUAL_KINDS = frozenset(
    {
        "PARAM_POINTEE_QUALIFIER_ADDED",
        "PARAM_POINTEE_QUALIFIER_CHANGED",
        "FUNC_RETURN_POINTEE_QUALIFIER_ADDED",
        "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED",
    }
)
SIZE = "TYPE_SIZE_CHANGED"
OFFSET = "TYPE_FIELD_OFFSET_CHANGED"
ALIGN = "TYPE_ALIGNMENT_CHANGED"


def declarations(family, key):
    if family in ("param", "return"):
        pointer = QUAL[key] + "int *"
        signature = (
            f"{pointer}api(void)" if family == "return" else f"void api({pointer}p)"
        )
        body = "return 0;" if family == "return" else "(void)p;"
        return signature + ";", signature + " {" + body + "}"
    if family == "union":
        extent, pack = key
        header = (
            f"#pragma pack(push,{pack})\nunion U {{ char bytes[{extent}]; unsigned long long wide; }};\n"
            "struct E { char lead; union U payload; char tail; };\n#pragma pack(pop)\nextern struct E obj;"
        )
        return header, "struct E obj;"
    if family == "bits":
        width, barrier = key
        decl = f"struct B {{ unsigned a:{width}; {'unsigned :0;' if barrier else ''} unsigned b:1; }};"
        return decl + "\nextern struct B obj;", "struct B obj;"
    methods = [(i, ref) for i, ref in enumerate(REF) if key & (1 << i)]
    header = "struct C {" + " ".join(f"int f(int) {ref};" for _, ref in methods) + "};"
    return header, "\n".join(
        f"int C::f(int) {ref} {{ return {i + 1}; }}" for i, ref in methods
    )


def layout_rows(family, values):
    if family == "bits":
        pos, size = values
        return {("B", "b", OFFSET): Bits(pos), ("B", None, SIZE): Bytes(size)}
    size, align, payload, tail, envelope = values
    return {
        ("U", None, SIZE): Bytes(size),
        ("U", None, ALIGN): Bytes(align),
        ("E", "payload", OFFSET): Bytes(payload),
        ("E", "tail", OFFSET): Bytes(tail),
        ("E", None, SIZE): Bytes(envelope),
        ("E", None, ALIGN): Bytes(align),
    }


def inputs(reduced):
    pairs = set()
    layouts = {"bits": {}, "union": {}}
    for family, *fields in csv.reader(TABLE.read_text().splitlines()):
        if family == "nested":
            # This fragment scores source conversions only.
            continue
        if family in ("qual", "callback"):
            ret, old, new = map(int, fields[:3])
            pairs.add(("return" if ret else "param", old, new))
        elif family == "overload":
            old, new = map(int, fields[:2])
            pairs.add((family, old, new))
        else:
            a, b, *values = map(int, fields)
            layouts[family][a, b] = layout_rows(family, values)
    for family, cases in layouts.items():
        for old, new in product(cases, repeat=2):
            if old[0] == new[0] or old[1] == new[1]:
                pairs.add((family, old, new))
    if reduced:
        pairs = {
            ("param", 0, 1),
            ("param", 1, 2),
            ("return", 0, 1),
            ("return", 1, 0),
            ("param", 1, 1),
            ("bits", (1, 0), (16, 0)),
            ("bits", (1, 0), (1, 1)),
            ("union", (7, 1), (8, 1)),
            ("union", (8, 1), (9, 1)),
            ("union", (7, 1), (7, 4)),
            ("overload", 1, 3),
            ("overload", 3, 2),
        }
    return sorted(pairs), layouts


def expectation(family, old, new, layouts, lane):
    if family in ("param", "return"):
        rows = []
        if old != new:
            if family == "param":
                kind = "PARAM_POINTEE_QUALIFIER_" + (
                    "CHANGED" if old & ~new else "ADDED"
                )
            else:
                kind = "FUNC_RETURN_POINTEE_QUALIFIER_" + (
                    "ADDED" if new & ~old else "REMOVED"
                )
            op = OPERATORS.get((family, old, new))
            if op and kind not in OP_BY_NAME[op].expected:
                raise ValueError(f"{op} disagrees with the qualifier model")
            rows.append(
                ExactRow(kind, "api", old=QUAL[old] + "int*", new=QUAL[new] + "int*")
            )
        return FindingAssertion(
            FindingScope(QUAL_KINDS, frozenset({"api"})),
            tuple(rows),
            unknown=""
            if lane == "headers.stripped"
            else "requires header type evidence",
        )
    if family == "overload":
        # Itanium ABI symbols for C::f(int), in REF order.
        symbols = ("_ZNR1C1fEi", "_ZNKR1C1fEi", "_ZNO1C1fEi", "_ZNKO1C1fEi")
        rows = []
        for i, symbol in enumerate(symbols):
            if (old ^ new) & (1 << i):
                kind = "FUNC_ADDED" if new & (1 << i) else "FUNC_REMOVED"
                if kind == "FUNC_REMOVED" and lane == "binary":
                    kind = "FUNC_REMOVED_ELF_ONLY"
                rows.append(ExactRow(kind, symbol))
        return FindingAssertion(
            FindingScope(
                frozenset({"FUNC_ADDED", "FUNC_REMOVED", "FUNC_REMOVED_ELF_ONLY"}),
                frozenset(symbols),
            ),
            tuple(rows),
        )
    before, after = layouts[family][old], layouts[family][new]
    rows = tuple(
        ExactRow(kind, entity, member, before[k], after[k])
        for k in before
        if before[k] != after[k]
        for entity, member, kind in [k]
    )
    scope = FindingScope(
        frozenset(k[2] for k in before), frozenset(k[0] for k in before)
    )
    assertion = FindingAssertion(scope, rows)
    if lane == "dwarf":
        return assertion.without_kinds(
            frozenset({ALIGN}), "requires alignment evidence"
        )
    return assertion


def run(cc, cxx, work, reduced):
    pairs, layouts = inputs(reduced)

    @cache
    def artifact(family, key):
        directory = work / f"{family}-{key}"
        directory.mkdir()
        header = directory / ("api.hpp" if family == "overload" else "api.h")
        decl, impl = declarations(family, key)
        header.write_text(decl + "\n")
        so = directory / "libapi.so"
        cpp = family == "overload"
        subprocess.run(
            [
                cxx if cpp else cc,
                "-std=c++17" if cpp else "-std=c11",
                "-fPIC",
                "-g",
                "-shared",
                "-x",
                "c++" if cpp else "c",
                "-",
                "-o",
                so,
            ],
            input=f'#include "{header.name}"\n{impl}\n',
            text=True,
            cwd=directory,
            check=True,
        )
        stripped = directory / "stripped" / so.name
        stripped.parent.mkdir()
        subprocess.run(["strip", "--strip-unneeded", "-o", stripped, so], check=True)
        return header, so, stripped

    @cache
    def snap(family, key, lane):
        header, so, stripped = artifact(family, key)
        return snapshot(
            so if lane == "dwarf" else stripped,
            [header] if lane == "headers.stripped" else [],
            version="1",
            is_cxx=family == "overload",
            backend="castxml",
            gcc_options=None,
        )

    for family, old, new in pairs:
        for lane in LANES:
            _judgement = CHECKER.judge(snap(family, old, lane), snap(family, new, lane))
            verdict, kinds, _, findings = (
                _judgement.verdict,
                _judgement.kinds,
                _judgement.disclosed,
                _judgement.findings,
            )
            if verdict == "REFUSED":
                raise RuntimeError((family, old, new, lane, kinds))
            assertion = expectation(family, old, new, layouts, lane)
            if lane == "binary" and family != "overload":
                status, problems = "inconclusive", ("stripped ELF lacks type evidence",)
            elif family in ("return", "param") and lane == "dwarf":
                status, problems = (
                    "inconclusive",
                    ("header projection requires declared type",),
                )
            else:
                if family == "overload":
                    # This projection scores exported identity and multiplicity only.
                    findings = tuple(
                        replace(f, old_value=None, new_value=None) for f in findings
                    )
                result = assertion.judge(findings)
                status, problems = (
                    result.status,
                    result.problems or ((result.why,) if result.why else ()),
                )
            yield dict(
                family=family,
                old=old,
                new=new,
                evidence=lane,
                verdict=verdict,
                status=status,
                problems=problems,
                kinds=sorted(kinds),
            )


def operator_records(records, family, work):
    """Feed the standard ledger only with ordinary, independently reconciled cells."""
    toolchain = newest(family)
    if toolchain is None:
        raise RuntimeError(f"no {family} compiler pair for the operator cells")
    ctx = CellContext.at(work)
    for op, seed in matrix():
        if op.name not in OPERATORS.values():
            continue
        config = default_config(seed.lang, toolchain).with_(
            evidence="headers", stripped=True
        )
        result = run_cell(op, seed, config, ctx)
        record = coverage.make_record(
            "language-scenarios",
            op,
            seed.name,
            config,
            status=result.status,
            cls=result.cls,
            verdict=result.verdict,
            produced=result.kinds,
            expectation=result.expectation,
            ran_consumers=coverage.ran_consumers(result.exec_truth),
            reason=result.reason,
        )
        coverage.write_record(record, records)
        if not record.verified.issuperset(op.expected):
            raise RuntimeError(
                f"{record.cell}: {result.cls} {result.reason} {result.reconciled}"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--reduced", action="store_true")
    parser.add_argument("--operator-records", type=Path)
    parser.add_argument(
        "--family",
        choices=("gcc", "clang"),
        default="gcc",
        help="toolchain family for standard operator records",
    )
    args = parser.parse_args()
    paths = {tool: shutil.which(tool) for tool in (args.cc, args.cxx, "strip")}
    missing = [tool for tool, path in paths.items() if path is None]
    unsupported = [f"missing executable: {tool}" for tool in missing]
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        unsupported.append("layout and symbol projections require x86-64 Linux SysV")
    if unsupported:
        args.output.write_text(
            json.dumps({"compared": 0, "unsupported": unsupported}) + "\n"
        )
        raise SystemExit(", ".join(unsupported))

    # Preserve driver symlinks such as clang++ while qualifying relative paths.
    cc, cxx = (str(Path(paths[name]).absolute()) for name in (args.cc, args.cxx))
    with tempfile.TemporaryDirectory() as directory:
        cells = list(run(cc, cxx, Path(directory), args.reduced))
    counts = Counter(cell["status"] for cell in cells)
    args.output.write_text(
        json.dumps(
            dict(
                compiler=subprocess.check_output(
                    [cc, "--version"], text=True
                ).splitlines()[0],
                compared=len(cells),
                unsupported=unsupported,
                statuses=counts,
                cells=cells,
            ),
            indent=2,
        )
        + "\n"
    )
    print(dict(counts))
    if args.operator_records:
        with tempfile.TemporaryDirectory() as directory:
            operator_records(args.operator_records, args.family, Path(directory))
    if counts["fail"]:
        raise SystemExit("Exact-row discrepancies recorded in " + str(args.output))
