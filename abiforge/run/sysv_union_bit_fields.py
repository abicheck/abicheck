# SPDX-License-Identifier: Apache-2.0
"""Replay transport of a union with an optional unsigned-long bit-field."""

from __future__ import annotations

import csv
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.run.sysv_bit_field_transport import _compare_replacement
from abiforge.run.sysv_unnamed_bit_fields import replay_scalar_carriers

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_union_bit_fields.csv"
)
NAMED_WITNESS = "sysv-union-named-bit-field-transport"
BARRIER_WITNESS = "sysv-union-zero-width-bit-field-compiler-transport"


def _read(path: Path) -> list[tuple[str, int, int, str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return [
            (key, int(size), int(align), gcc, clang)
            for key, size, align, gcc, clang in csv.reader(stream)
        ]


def certified_schedule(
    *, compact: bool = False
) -> list[tuple[str, int, int, str, str]]:
    rows = _read(EXPORT)
    basis = _read(EXPORT.with_stem(f"{EXPORT.stem}_basis"))
    if [row[0] for row in rows] != ["absent", "0", "1", "5", "32", "64"] or len(
        basis
    ) != 3:
        raise ValueError("unexpected union bit-field certificate extent")
    if any(row not in rows for row in basis) or {row[3:] for row in basis} != {
        row[3:] for row in rows
    }:
        raise ValueError("union bit-field basis loses a compiler transport pair")
    return basis if compact else rows


def replay(
    root: Path, compiler: str, language: str, *, compact: bool = False
) -> dict[str, object]:
    return replay_scalar_carriers(
        root, compiler, language, certified_schedule(compact=compact), union=True
    )


def _provider(bit_field: str, *, control: bool = False) -> Source:
    header = (
        f"union Datum {{ double active; {bit_field} }};\n"
        "int receive(union Datum, unsigned long, double);\n"
    )
    body = (
        "volatile double keep = item.active; return (int)keep;"
        if control
        else "return (int)item.active;"
    )
    return Source(
        header,
        '#include "api.h"\n'
        '_Static_assert(sizeof(union Datum) == 8 && _Alignof(union Datum) == 8, "shape");\n'
        f"int receive(union Datum item, unsigned long gp, double fp) {{ {body} }}\n",
    )


_CLIENT = (
    "int main(void) { union Datum item = {.active = 11.0}; "
    "return receive(item, 0x4037000000000000UL, 23.0); }\n"
)


def compare_named(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        _provider(""),
        _provider("unsigned long other : 5;"),
        _provider("", control=True),
        _CLIENT,
        [11, 23, 11],
    )
    base = "long unsigned int" if frontend == "castxml" else "unsigned long"
    evidence = {
        (f.kind, f.symbol, f.field_name, f.old_value, f.new_value, f.affected_symbols)
        for f in changed.findings
    }
    if evidence != {
        ("UNION_FIELD_ADDED", "Datum", "other", None, base, ("receive",)),
        (
            "VALUE_ABI_TRAIT_CHANGED",
            "receive",
            None,
            "p0:regs(SSE)",
            "p0:regs(INTEGER)",
            (),
        ),
    }:
        raise ValueError(f"unexpected named union bit-field findings: {changed}")
    return {**receipt, "carriers": ["SSE", "INTEGER"]}


def compare_barrier(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    alternate, carriers = (
        ("clang", ["INTEGER", "SSE"])
        if compiler == "gcc"
        else ("gcc", ["SSE", "INTEGER"])
    )
    field = "unsigned long : 0;"
    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        _provider(field),
        _provider(field),
        _provider(field, control=True),
        _CLIENT,
        [11, 23, 11],
        replacement_compiler=alternate,
        build_flags=("-fcf-protection=none", "-nostdlib"),
        expected_l2="NO_CHANGE",
    )
    if changed.findings:
        raise ValueError(
            f"unexpected L2 evidence for identical union declarations: {changed}"
        )
    return {**receipt, "carriers": carriers, "frozen_client_verdict": "BREAKING"}
