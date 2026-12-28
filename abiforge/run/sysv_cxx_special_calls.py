# SPDX-License-Identifier: Apache-2.0
"""Verify indirect parameters and hidden result pointers through frozen clients."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_special_calls import (
    LAYOUTS,
    Layout,
    case_name,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.l2_representatives import call_signature
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <new>
int main(int argc, char**) {
    static_assert(sizeof(Input) == 8 && alignof(Input) == 8);
    static_assert(sizeof(Output) == 8 && alignof(Output) == 8);
    Input guard;
    guard.word = 85;
    Input value;
    value.word = reinterpret_cast<unsigned long>(&guard);
    const auto arg = accept_value(value, &guard);
    Output box{23}, extra{29}, last{31};
    alignas(Output) unsigned char bytes[sizeof(Output)];
    __builtin_memset(bytes, 0, sizeof(bytes));
    asm volatile("" : "+m"(bytes));
    Output* placed = new (bytes) Output(make_value(&box, &extra, &last));
    asm volatile("" : "+m"(bytes));
    unsigned long raw;
    __builtin_memcpy(&raw, bytes, sizeof(raw));
    placed->~Output();
    std::printf("%lu %d ", arg, raw == 61);
    if (argc > 1) std::printf("%lu ", box.word);
}
"""


def _provider(layout: Layout, *, control: bool = False) -> Source:
    copy = (
        "(const Input& other) : word(other.word) {}"
        if layout.user_copy
        else "(const Input&) = default;"
    )
    dtor = "() {}" if layout.user_destructor else "() = default;"
    header = (
        f"struct Input {{ unsigned long word; Input() = default; Input{copy} }};\n"
        f"struct Output {{ unsigned long word; ~Output{dtor} }};\n"
        'extern "C" unsigned long accept_value(Input, const Input*) noexcept;\n'
        'extern "C" Output make_value(Output*, Output*, Output*) noexcept;\n'
    )
    storage = (
        "volatile unsigned long word = v.word;"
        if control
        else "const unsigned long word = v.word;"
    )
    implementation = f"""\
#include "api.h"
extern "C" unsigned long accept_value(Input v, const Input* guard) noexcept {{
    {storage}
    if (word == reinterpret_cast<unsigned long>(guard)) return 1;
    return word == 85 ? 2 : 0;
}}
extern "C" Output make_value(Output*, Output*, Output*) noexcept {{ return Output{{61}}; }}
"""
    return Source(header, implementation, is_cxx=True)


def _check_clang_signatures(
    folder: Path, layout: Layout
) -> dict[str, tuple[str, list[str], bool]]:
    # Independent of both the GCC-produced ELF and the Clang header extractor.
    ir = subprocess.check_output(
        [
            "clang++",
            "-std=c++17",
            "-O2",
            "-Wno-return-type-c-linkage",
            "-S",
            "-emit-llvm",
            "pilot.cpp",
            "-o",
            "-",
        ],
        cwd=folder,
        text=True,
        timeout=30,
    )
    (folder / "pilot.ll").write_text(ir)
    actual = {name: call_signature(ir, name) for name in ("accept_value", "make_value")}
    expected = {
        "accept_value": ("i64", ["ptr" if layout.user_copy else "i64", "ptr"], False),
        "make_value": ("void", ["ptr"] * 4, True)
        if layout.user_destructor
        else ("i64", ["ptr"] * 3, False),
    }
    if actual != expected:
        raise ValueError(f"{layout.name}: unexpected Clang call signatures {actual}")
    return actual


def _compare_pair(root: Path, old: Layout, new: Layout) -> dict[str, Any]:
    name = case_name(old, new)
    candidate = root / (new.name if old != new else f"control-{new.name}")
    out = root / f"compare-{name}"
    out.mkdir()
    elf = compare_stripped_cxx(
        root / old.name, candidate, out, headers=False, expected=1
    )
    header = compare_stripped_cxx(
        root / old.name, candidate, out, headers=True, expected=4 if old != new else 0
    )
    findings = header["changes"]
    convention_kinds = {"value_abi_trait_changed", "struct_return_convention_changed"}
    observed = {
        (x["kind"], x["symbol"], x.get("old_value"), x.get("new_value"))
        for x in findings
        if x["kind"] in convention_kinds
    }
    required = set()
    if old.user_copy != new.user_copy:
        before = "p0:nontrivial" if old.user_copy else "p0:trivial"
        after = "p0:nontrivial" if new.user_copy else "p0:trivial"
        required.add(("value_abi_trait_changed", "accept_value", before, after))
    if old.user_destructor != new.user_destructor:
        before = "memory (sret)" if old.user_destructor else "regs(INTEGER)"
        after = "memory (sret)" if new.user_destructor else "regs(INTEGER)"
        required.add(("struct_return_convention_changed", "Output", before, after))
    if observed != required or (old == new and findings):
        raise ValueError(f"{name}: unexpected L2 findings {findings}")
    keys = (
        "kind",
        "symbol",
        "description",
        "old_value",
        "new_value",
        "compatibility_decision",
    )
    return {
        "l0": elf["verdict"],
        "l2": header["verdict"],
        "diagnostics": sorted(
            ({key: f.get(key) for key in keys} for f in findings),
            key=lambda row: tuple(str(row[k]) for k in keys),
        ),
    }


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    signatures = {}
    for layout in LAYOUTS:
        old = root / layout.name
        baseline = _build(old, _provider(layout))
        control = _build(
            root / f"control-{layout.name}", _provider(layout, control=True)
        )
        if baseline["elf_sha256"] == control["elf_sha256"]:
            raise ValueError(f"{layout.name}: control must change the provider")
        if audit:
            signatures[layout.name] = _check_clang_signatures(old, layout)
        client = compile_frozen_client(old, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())
        original = observe_frozen_client(client, old, *(("audit",) if audit else ()))
        expected = observations(layout, layout)
        if original != (expected if audit else expected[:2]):
            raise ValueError(
                f"{layout.name}: unexpected released call results {original}"
            )

    pairs = tuple(product(LAYOUTS, repeat=2))
    basis = tuple(dict.fromkeys(representative(*pair) for pair in pairs))
    reports = {pair: _compare_pair(root, *pair) for pair in (pairs if audit else basis)}
    if audit:
        for pair in pairs:
            if reports[pair] != reports[representative(*pair)]:
                raise ValueError(f"{case_name(*pair)}: diagnostic transfer failed")
        if len({json.dumps(reports[pair], sort_keys=True) for pair in basis}) != len(
            basis
        ):
            raise ValueError(
                "diagnostics no longer distinguish all nine transition classes"
            )

    rows = {}
    for old_layout, new in pairs:
        name = case_name(old_layout, new)
        candidate = root / (new.name if old_layout != new else f"control-{new.name}")
        client, digest = clients[old_layout]
        expected = observations(old_layout, new)
        compact = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        if compact != expected[:2] or (reference is not None and reference != expected):
            raise ValueError(
                f"{name}: unexpected native results {compact}, {reference}"
            )
        compared = (old_layout, new) if audit else representative(old_layout, new)
        rows[name] = {
            "compact": compact,
            "reference": reference,
            "comparison_case": case_name(*compared),
            "client_sha256": digest,
            **reports[compared],
        }
    if any(sha256(c.read_bytes()).hexdigest() != h for c, h in clients.values()):
        raise ValueError("frozen special-member clients changed during replay")
    return {"rows": rows, "clang_signatures": signatures}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="compare representatives and omit the extra call audit",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
