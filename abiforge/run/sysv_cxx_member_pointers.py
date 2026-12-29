# SPDX-License-Identifier: Apache-2.0
"""Replay data and function member-pointer returns in a frozen client."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_member_pointers import (
    RELEASED,
    SELECTIONS,
    Layout,
    Selection,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_CLIENT = r"""
#include "api.h"
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
int main(int argc, char** argv) {
    const Data data = choose_data();
    static_assert(sizeof(Data) == sizeof(std::ptrdiff_t));
    std::ptrdiff_t offset;
    if (argc > 1 && std::strcmp(argv[1], "data-offset") == 0) {
        std::memcpy(&offset, &data, sizeof(data));
        std::printf("%td\n", offset);
        return 0;
    }
    const Method method = choose_method();
    if (argc == 1 || std::strcmp(argv[1], "encoding") != 0) {
        Owner local;
        std::printf("%d %d\n", data ? local.*data : 0, method ? (local.*method)() : 0);
    }
    if (argc > 1) {
        struct MethodWords { std::uintptr_t pointer; std::ptrdiff_t adjustment; };
        static_assert(sizeof(Method) == sizeof(MethodWords));
        MethodWords words;
        std::memcpy(&offset, &data, sizeof(data));
        std::memcpy(&words, &method, sizeof(method));
        const bool encoded_virtual = (words.pointer & 1u) != 0;
        int tag = words.pointer == 0 ? 0 : encoded_virtual ? 2 : 1;
        std::printf("%td %d %td %lu\n", offset, tag, tag ? words.adjustment : 0,
                    encoded_virtual ? static_cast<unsigned long>(words.pointer) : 0ul);
    }
}
"""


def _build_provider(
    folder: Path,
    layout: Layout,
    selection: Selection,
    *,
    control: bool = False,
) -> str:
    header = (
        "struct Left { virtual int eval() const; int data = 11; };\n"
        "struct Right { virtual int eval() const; int read() const; int data = 29; };\n"
        f"struct Owner : {', '.join(layout.order)} {{}};\n"
        "using Data = int Owner::*;\n"
        "using Method = int (Owner::*)() const;\n"
        'extern "C" Data choose_data();\n'
        'extern "C" Method choose_method();\n'
        'extern "C" int probe(const Owner&);\n'
    )
    read = "volatile unsigned selected" if control else "const unsigned selected"
    implementation = f"""\
#include "api.h"
int Left::eval() const {{ return 100 + data; }}
int Right::eval() const {{ return 200 + data; }}
int Right::read() const {{ return 300 + data; }}
static volatile unsigned data_select = {int(selection.data)};
static volatile unsigned method_select = {int(selection.method)};
extern "C" int probe(const Owner& owner) {{ return owner.Left::data; }}
extern "C" Data choose_data() {{
    {read} = data_select;
    if (selected == 1) return static_cast<Data>(&Left::data);
    if (selected == 2) return static_cast<Data>(&Right::data);
    return nullptr;
}}
extern "C" Method choose_method() {{
    {read} = method_select;
    if (selected == 1) return static_cast<Method>(&Right::read);
    if (selected == 2) return static_cast<Method>(&Right::eval);
    return nullptr;
}}
"""
    info = _build(folder, Source(header, implementation, is_cxx=True))
    _compile_database(
        folder,
        "pilot.cpp",
        [info["compiler"], *info["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    digest: str = info["elf_sha256"]
    return digest


def replay_declared(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    for layout in Layout:
        old_dir = root / layout
        original = _build_provider(old_dir, layout, RELEASED)
        control = _build_provider(
            root / f"control-{layout}", layout, RELEASED, control=True
        )
        if original == control:
            raise ValueError(f"{layout}: control must change provider code")
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())
        if (
            observe_frozen_client(client, old_dir, "data-offset")
            != RELEASED.encoding(layout)[:1]
        ):
            raise ValueError(f"{layout}: unexpected released member-pointer encoding")

    rows = {}
    for old, new in product(Layout, repeat=2):
        name = f"{old}-to-{new}"
        candidate = root / (new if old != new else f"control-{new}")
        client, digest = clients[old]
        # Inspect object representations only. Applying a pointer to a class
        # instantiated with the wrong layout is outside the C++ contract.
        offset = observe_frozen_client(client, candidate, "data-offset")
        encoding = (
            observe_frozen_client(client, candidate, "encoding") if audit else None
        )
        if offset != RELEASED.encoding(new)[:1] or (
            encoding is not None and encoding != RELEASED.encoding(new)
        ):
            raise ValueError(
                f"{name}: unexpected replacement member-pointer encoding {offset}, {encoding}"
            )
        out = root / f"compare-{name}"
        out.mkdir()
        elf = compare_stripped_cxx(
            root / old, candidate, out, headers=False, expected=1
        )
        headers = compare_stripped_cxx(
            root / old, candidate, out, headers=True, expected=4 if old != new else 0
        )
        findings = {
            (f["kind"], f["symbol"], f.get("old_value"), f.get("new_value"))
            for f in headers["changes"]
        }
        required = {
            (
                "base_class_position_changed",
                "Owner",
                repr(list(old.order)),
                repr(list(new.order)),
            ),
            (
                "base_class_offset_changed",
                "Owner",
                str(8 * old.right_offset),
                str(8 * new.right_offset),
            ),
            (
                "base_class_offset_changed",
                "Owner",
                str(8 * (16 - old.right_offset)),
                str(8 * (16 - new.right_offset)),
            ),
        }
        if (old != new and not required <= findings) or (old == new and findings):
            raise ValueError(f"{name}: unexpected L2 result {findings}")
        rows[name] = {
            "old_data_offset": RELEASED.encoding(old)[0],
            "data_offset": offset[0],
            "old_encoding": RELEASED.encoding(old) if audit else None,
            "encoding": encoding,
            "l0": elf["verdict"],
            "l2": headers["verdict"],
            "client_sha256": digest,
            "findings": sorted(findings),
        }
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("frozen layout clients changed during replay")
    return rows


def replay_hidden(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    layout = Layout.LEFT_FIRST
    old = root / "released"
    baseline = _build_provider(old, layout, RELEASED)
    client = compile_frozen_client(old, "client", _CLIENT)
    digest = sha256(client.read_bytes()).hexdigest()
    if observe_frozen_client(client, old, "audit") != (
        *RELEASED.results,
        *RELEASED.encoding(layout),
    ):
        raise ValueError("released member-pointer values did not match the fixture")

    rows = {}
    for selection in SELECTIONS:
        candidate = root / selection.name
        updated = _build_provider(
            candidate, layout, selection, control=selection == RELEASED
        )
        if baseline == updated:
            raise ValueError(f"{selection.name}: candidate must change provider code")
        results = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        if results != selection.results or (
            reference is not None
            and reference != (*results, *selection.encoding(layout))
        ):
            raise ValueError(
                f"{selection.name}: unexpected frozen-client results {results}, {reference}"
            )
        out = root / f"compare-{selection.name}"
        out.mkdir()
        elf = compare_stripped_cxx(old, candidate, out, headers=False, expected=1)
        headers = compare_stripped_cxx(old, candidate, out, headers=True, expected=0)
        source = _compare(
            out,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            operands=(old, candidate),
        )
        wanted = {
            symbol
            for symbol, unchanged in (
                ("choose_data", selection.data == RELEASED.data),
                ("choose_method", selection.method == RELEASED.method),
            )
            if not unchanged
        }
        findings = [
            (f["kind"], f["symbol"], f.get("old_value"), f.get("new_value"))
            for f in source["changes"]
        ]
        if (
            headers["verdict"] != "NO_CHANGE"
            or headers["changes"]
            or source["verdict"] != ("COMPATIBLE_WITH_RISK" if wanted else "NO_CHANGE")
            or {(kind, symbol) for kind, symbol, _, _ in findings}
            != {("source_member_pointer_target_changed", symbol) for symbol in wanted}
        ):
            raise ValueError(
                f"{selection.name}: unexpected checker findings {findings}"
            )
        rows[selection.name] = {
            "results": results,
            "encoding": reference[2:] if reference is not None else None,
            "l0": elf["verdict"],
            "l2": headers["verdict"],
            "l4_l5": source["verdict"],
            "findings": findings,
        }
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen member-pointer client changed during replay")
    pairs = {
        f"{a}:{b}": left["results"] == right["results"]
        for (a, left), (b, right) in product(rows.items(), repeat=2)
    }
    return {"client_sha256": digest, "rows": rows, "native_pairs": pairs}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="use only the separating observations"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    args.output.mkdir()
    result = {
        "declared": replay_declared(args.output / "declared", audit=not args.compact),
        "hidden": replay_hidden(args.output / "hidden", audit=not args.compact),
    }
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
