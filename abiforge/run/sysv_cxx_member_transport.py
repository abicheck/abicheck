# SPDX-License-Identifier: Apache-2.0
"""Frozen clients for member-pointer register allocation and aggregate storage."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_member_transport import (
    LAYOUTS,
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
#include <type_traits>
template<typename T> T pointer() {
    if constexpr (std::is_same_v<T, Data>) return static_cast<Data>(&Right::data);
    else return static_cast<Method>(&Right::value);
}
int main(int argc, char**) {
    static_assert(sizeof(Data) == 8 && sizeof(Method) == 16);
    static_assert(sizeof(Packet) == 32 && alignof(Packet) == 8);
    Packet packet{};
    packet.data = pointer<Data>();
    packet.method = pointer<Method>();
    packet.marker = 444;
    std::printf("%lu %ld\n", parameter(pointer<Key>(), 173, 197), stored_data(packet));
    if (argc > 1) {
        std::printf("%lu %ld\n",
                    pressure(3, 5, 7, 11, 13, pointer<Key>(), 173, 197),
                    stored_method(packet));
    }
}
"""


def _provider(layout: Layout, *, control: bool = False) -> Source:
    key = "Method" if layout.method_parameter else "Data"
    fields = (
        "Method method; Data data;"
        if layout.method_first
        else "Data data; Method method;"
    )
    header = (
        "struct Left { virtual int value() const; int data = 11; };\n"
        "struct Right { virtual int value() const; int data = 29; };\n"
        "struct Owner : Left, Right {};\n"
        "using Data = int Owner::*;\n"
        "using Method = int (Owner::*)() const;\n"
        f"using Key = {key};\n"
        f"struct Packet {{ {fields} unsigned long marker; }};\n"
        'extern "C" unsigned long parameter(Key, unsigned long marker, unsigned long tail);\n'
        'extern "C" unsigned long pressure(unsigned long, unsigned long, unsigned long, unsigned long,\n'
        "                                  unsigned long, Key, unsigned long marker, unsigned long tail);\n"
        'extern "C" long stored_data(Packet);\n'
        'extern "C" long stored_method(Packet);\n'
    )
    body = (
        "volatile unsigned long value = marker; return value;"
        if control
        else "return marker;"
    )
    code = f"""\
#include "api.h"
int Left::value() const {{ return data; }}
int Right::value() const {{ return data; }}
extern "C" unsigned long parameter(Key, unsigned long marker, unsigned long) {{ {body} }}
extern "C" unsigned long pressure(unsigned long, unsigned long, unsigned long, unsigned long,
                                  unsigned long, Key, unsigned long marker, unsigned long) {{ {body} }}
extern "C" long stored_data(Packet packet) {{
    long result;
    __builtin_memcpy(&result, &packet.data, sizeof(result));
    return result;
}}
extern "C" long stored_method(Packet packet) {{
    long result;
    __builtin_memcpy(&result, &packet.method, sizeof(result));
    return result;
}}
"""
    return Source(header, code, is_cxx=True)


def _compare_pair(root: Path, old: Layout, new: Layout) -> dict[str, Any]:
    name = case_name(old, new)
    candidate = root / (new.name if old != new else f"control-{new.name}")
    out = root / f"compare-{name}"
    out.mkdir()
    elf = compare_stripped_cxx(
        root / old.name, candidate, out, headers=False, expected=1
    )
    headers = compare_stripped_cxx(
        root / old.name,
        candidate,
        out,
        headers=True,
        expected=4 if old != new else 0,
    )
    findings = headers["changes"]
    parameter_findings = {
        (f["symbol"], f["old_value"], f["new_value"])
        for f in findings
        if f["kind"] == "func_params_changed"
    }
    old_key = "int (Owner::*)() const" if old.method_parameter else "int Owner::*"
    new_key = "int (Owner::*)() const" if new.method_parameter else "int Owner::*"
    tail = ", unsigned long, unsigned long"
    expected_functions = (
        {
            ("parameter", old_key + tail, new_key + tail),
            (
                "pressure",
                "unsigned long, " * 5 + old_key + tail,
                "unsigned long, " * 5 + new_key + tail,
            ),
        }
        if old.method_parameter != new.method_parameter
        else set()
    )
    if parameter_findings != expected_functions:
        raise ValueError(f"{name}: unexpected parameter findings {parameter_findings}")
    offsets = {
        (f["description"], f["old_value"], f["new_value"])
        for f in findings
        if f["kind"] == "type_field_offset_changed" and f["symbol"] == "Packet"
    }
    expected_offsets = {
        (f"Field offset changed: Packet::{field} ({a} → {b} bits)", str(a), str(b))
        for field, a, b in zip(
            ("data", "method"), old.field_offsets, new.field_offsets, strict=True
        )
        if a != b
    }
    if offsets != expected_offsets or (old == new and findings):
        raise ValueError(f"{name}: unexpected field-offset findings {findings}")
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
        "l2": headers["verdict"],
        "diagnostics": sorted(
            ({key: f.get(key) for key in keys} for f in findings),
            key=lambda row: tuple(str(row[k]) for k in keys),
        ),
    }


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    for layout in LAYOUTS:
        old_dir = root / layout.name
        baseline = _build(old_dir, _provider(layout))
        control = _build(
            root / f"control-{layout.name}", _provider(layout, control=True)
        )
        if baseline["elf_sha256"] == control["elf_sha256"]:
            raise ValueError(f"{layout.name}: control must change the provider")
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())
        baseline_observations = observe_frozen_client(
            client, old_dir, *(("audit",) if audit else ())
        )
        expected = observations(layout, layout)
        if baseline_observations != (expected if audit else expected[:2]):
            raise ValueError(
                f"{layout.name}: unexpected reference result {baseline_observations}"
            )

    pairs = tuple(product(LAYOUTS, repeat=2))
    basis = tuple(dict.fromkeys(representative(old, new) for old, new in pairs))
    reports = {pair: _compare_pair(root, *pair) for pair in (pairs if audit else basis)}
    if audit:
        for old, new in pairs:
            canonical = representative(old, new)
            if reports[(old, new)] != reports[canonical]:
                raise ValueError(f"{case_name(old, new)}: diagnostic transfer failed")
        if len({json.dumps(reports[pair], sort_keys=True) for pair in basis}) != len(
            basis
        ):
            raise ValueError(
                "the representative diagnostics no longer separate all transition classes"
            )

    rows = {}
    for old, new in pairs:
        name = case_name(old, new)
        candidate = root / (new.name if old != new else f"control-{new.name}")
        client, digest = clients[old]
        expected = observations(old, new)
        compact = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        if compact != expected[:2] or (reference is not None and reference != expected):
            raise ValueError(
                f"{name}: unexpected native results {compact}, {reference}"
            )
        comparison = representative(old, new) if not audit else (old, new)
        rows[name] = {
            "compact": compact,
            "reference": reference,
            "client_sha256": digest,
            "comparison_case": case_name(*comparison),
            **reports[comparison],
        }
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("frozen member-pointer clients changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="run one comparison per diagnostic class and omit the two extra native probes",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
