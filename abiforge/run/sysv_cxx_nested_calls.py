# SPDX-License-Identifier: Apache-2.0
"""Observe nested aggregates in GP/SSE registers, on the stack, and on return."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_nested_calls import (
    Layout,
    case_name,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstdio>
static void show(Words w) { std::printf("%lu %lu ", w.code, w.payload); }
int main(int argc, char**) {
    static_assert(sizeof(Packet) == 16 && alignof(Packet) == 8);
    Packet p{};
    p.nested.code = 17;
    const unsigned long bits = 0x3ff0000000000000UL;
    __builtin_memcpy(&p.nested.payload, &bits, 8);
    show(consume(p, 0x4000000000000000UL, 3.0));
    show(pressure(3, 5, 7, 11, 13, 19, p));
    if (argc > 1) {
        Packet result = emit();
        Words received{result.nested.code, 0};
        __builtin_memcpy(&received.payload, &result.nested.payload, 8);
        show(received);
    }
}
"""


def _provider(layout: Layout, *, control: bool = False) -> Source:
    payload = "unsigned long payload" if layout.integer_payload else "double payload"
    fields = (
        f"{payload}; unsigned long code;"
        if layout.reversed_fields
        else f"unsigned long code; {payload};"
    )
    header = (
        f"struct Fields {{ {fields} }};\n"
        "struct Packet { Fields nested; };\n"
        "struct Words { unsigned long code; unsigned long payload; };\n"
        'extern "C" Words consume(Packet, unsigned long, double);\n'
        'extern "C" Words pressure(unsigned long, unsigned long, unsigned long, unsigned long,\n'
        "                          unsigned long, unsigned long, Packet);\n"
        'extern "C" Packet emit();\n'
    )
    # Assign the unused return register so an incompatible caller observes a
    # deterministic word. The compiler still lowers the real C++ return.
    if layout.integer_payload:
        seed = (
            'register double spare asm("xmm0") = 6.0; asm volatile("" :: "x"(spare));'
        )
    else:
        seed = 'register unsigned long spare asm("rdx") = 0x4014000000000000UL; asm volatile("" :: "r"(spare));'
    code_word = (
        "volatile unsigned long code = p.nested.code;"
        if control
        else "const unsigned long code = p.nested.code;"
    )
    implementation = f"""\
#include "api.h"
static Words words(Packet p) {{
    {code_word}
    Words w{{code, 0}};
    __builtin_memcpy(&w.payload, &p.nested.payload, 8);
    return w;
}}
extern "C" Words consume(Packet p, unsigned long, double) {{ return words(p); }}
extern "C" Words pressure(unsigned long, unsigned long, unsigned long, unsigned long,
                          unsigned long, unsigned long, Packet p) {{ return words(p); }}
extern "C" Packet emit() {{
    {seed}
    Packet p{{}};
    p.nested.code = 17;
    const unsigned long bits = 0x3ff0000000000000UL;
    __builtin_memcpy(&p.nested.payload, &bits, 8);
    return p;
}}
"""
    return Source(header, implementation, is_cxx=True)


def _compare_pair(root: Path, old: Layout, new: Layout) -> dict[str, Any]:
    name = case_name(old, new)
    candidate = root / (new if old != new else f"control-{new}")
    out = root / f"compare-{name}"
    out.mkdir()
    elf = compare_stripped_cxx(root / old, candidate, out, headers=False, expected=1)
    header = compare_stripped_cxx(
        root / old, candidate, out, headers=True, expected=4 if old != new else 0
    )
    findings = header["changes"]
    observed = {
        (x["kind"], x["symbol"], x.get("old_value"), x.get("new_value"))
        for x in findings
    }
    required = set()
    if old != new:
        required = {
            ("struct_return_convention_changed", "Packet", old.classes, new.classes),
            (
                "value_abi_trait_changed",
                "consume",
                f"p0:{old.classes}",
                f"p0:{new.classes}",
            ),
            (
                "value_abi_trait_changed",
                "pressure",
                f"p6:{old.classes}",
                f"p6:{new.classes}",
            ),
        }
    if old.integer_payload != new.integer_payload:
        required.add(
            (
                "type_field_type_changed",
                "Fields",
                "unsigned long" if old.integer_payload else "double",
                "unsigned long" if new.integer_payload else "double",
            )
        )
    if old.reversed_fields != new.reversed_fields:
        required.update(
            {
                ("type_field_offset_changed", "Fields", "0", "64"),
                ("type_field_offset_changed", "Fields", "64", "0"),
            }
        )
    if observed != required or len(findings) != len(required):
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
    for layout in Layout:
        old_dir = root / layout
        baseline = _build(old_dir, _provider(layout))
        control = _build(root / f"control-{layout}", _provider(layout, control=True))
        if baseline["elf_sha256"] == control["elf_sha256"]:
            raise ValueError(f"{layout}: control must change the provider")
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())
        expected = observations(layout, layout)
        seen = observe_frozen_client(client, old_dir, *(("audit",) if audit else ()))
        if seen != (expected if audit else expected[:4]):
            raise ValueError(f"{layout}: unexpected original result {seen}")

    pairs = tuple(product(Layout, repeat=2))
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
                "diagnostics no longer distinguish all seven transition classes"
            )

    rows = {}
    for old, new in pairs:
        candidate = root / (new if old != new else f"control-{new}")
        client, digest = clients[old]
        compact = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        expected = observations(old, new)
        name = case_name(old, new)
        if compact != expected[:4] or (reference is not None and reference != expected):
            raise ValueError(
                f"{name}: unexpected native results {compact}, {reference}"
            )
        comparison = (old, new) if audit else representative(old, new)
        rows[name] = {
            "compact": compact,
            "reference": reference,
            "comparison_case": case_name(*comparison),
            "client_sha256": digest,
            **reports[comparison],
        }
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("frozen nested-aggregate clients changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="compare representatives and omit the return audit",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
