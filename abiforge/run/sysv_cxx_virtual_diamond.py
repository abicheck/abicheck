# SPDX-License-Identifier: Apache-2.0
"""Replay frozen virtual dispatch through both arms of a shared-root diamond."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_virtual_diamond import (
    METHODS,
    ORDERS,
    Edit,
    Order,
    edits,
    native,
    order_name,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
struct Root {
    ROOT_ORDER
    unsigned long value;
};
struct Left : virtual Root { unsigned long left; };
struct Right : virtual Root { unsigned long right; };
struct Diamond : BRANCH_ORDER {
    int alpha() const override;
    int beta() const override;
    int gamma() const override;
};
extern "C" Left* get_left();
extern "C" Right* get_right();
extern "C" int take_receiver_match();
"""
_PROVIDER = """\
#include "api.h"
int Root::alpha() const { return 1; }
int Root::beta() const { return 2; }
int Root::gamma() const { return 3; }
static Diamond object;
static const Diamond* seen;
int Diamond::alpha() const { seen = this; CONTROL int result = 17; return result; }
int Diamond::beta() const { seen = this; return 29; }
int Diamond::gamma() const { seen = this; return 43; }
extern "C" Left* get_left() { return &object; }
extern "C" Right* get_right() { return &object; }
extern "C" int take_receiver_match() {
    const bool ok = seen == &object;
    seen = nullptr;
    return ok;
}
"""
_CLIENT = r"""
#include "api.h"
#include <cstdint>
#include <cstdio>
#include <initializer_list>

static void print_observation(int value) {
    std::printf("%d %d ", value, take_receiver_match());
}
int main(int argc, char**) {
    Left* left = get_left();
    Right* right = get_right();
    const Root* a = left;
    const Root* b = right;
    if (argc > 1) {
        std::printf("%d %lu %lu ", a == b,
            static_cast<unsigned long>(reinterpret_cast<std::uintptr_t>(a) -
                                       reinterpret_cast<std::uintptr_t>(left)),
            static_cast<unsigned long>(reinterpret_cast<std::uintptr_t>(b) -
                                       reinterpret_cast<std::uintptr_t>(right)));
        for (const Root* base : {a, b}) {
            print_observation(base->alpha());
            print_observation(base->beta());
            print_observation(base->gamma());
        }
    } else {
        print_observation(a->alpha());
        print_observation(b->beta());
    }
}
"""


def _source(right_primary: bool, order: Order, *, control: bool) -> Source:
    header = _HEADER.replace(
        "BRANCH_ORDER", "Right, Left" if right_primary else "Left, Right"
    ).replace("ROOT_ORDER", "\n    ".join(f"virtual int {m}() const;" for m in order))
    return Source(
        header, _PROVIDER.replace("CONTROL", "volatile" if control else ""), is_cxx=True
    )


def _path(
    root: Path, right_primary: bool, order: Order, *, control: bool = False
) -> Path:
    branch = "right" if right_primary else "left"
    return root / f"{branch}-{order_name(order)}{('-control' if control else '')}"


def _compiler_table(folder: Path, order: Order) -> dict[str, Any]:
    ir = subprocess.check_output(
        [
            "clang++",
            "-std=c++17",
            "-O2",
            "-Xclang",
            "-fdump-vtable-layouts",
            "-c",
            "pilot.cpp",
            "-o",
            "clang.o",
        ],
        cwd=folder,
        text=True,
        timeout=30,
    )
    group = ir.split("Vtable for 'Diamond'", 1)[1].split(
        "Virtual base offset offsets", 1
    )[0]
    addr = re.search(r"\(Root, (\d+)\) vtable address --", group)
    if addr is None or int(addr[1]) != 32:
        raise ValueError(f"{folder}: missing shared virtual root at offset 32")
    slots = re.findall(r"int Diamond::(\w+)\(\) const", group[addr.end() :])
    adjustments = re.findall(
        r"\[this adjustment: 0 non-virtual, (-\d+) vcall offset offset\]",
        group[addr.end() :],
    )
    if slots != list(order) or adjustments != ["-24", "-32", "-40"]:
        raise ValueError(
            f"{folder}: unexpected virtual root slots {slots}, {adjustments}"
        )
    return {
        "root_offset": int(addr[1]),
        "slots": slots,
        "vcall_offsets": list(map(int, adjustments)),
    }


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    script = root / "hide-thunks.map"
    script.write_text("{ global: *; local: _ZTv*; };\n", encoding="utf-8")
    clients = {}
    compiler_tables = {}
    providers = {}
    exports: set[str] | None = None
    for branch in (False, True):
        for order, control in (*((item, False) for item in ORDERS), (METHODS, True)):
            folder = _path(root, branch, order, control=control)
            provider = _build(
                folder,
                _source(branch, order, control=control),
                extra_flags=(f"-Wl,--version-script={script}",),
            )
            providers[folder.name] = provider["elf_sha256"]
            names = subprocess.check_output(
                ["nm", "-D", "-P", "--defined-only", folder / "libpilot.so"],
                text=True,
                timeout=30,
            )
            found = {line.split()[0] for line in names.splitlines()}
            if any(n.startswith("_ZTv") for n in found) or (
                exports is not None and found != exports
            ):
                raise ValueError(f"{folder}: dynamic export surface changed")
            exports = found
            if control:
                if providers[folder.name] == providers[_path(root, branch, order).name]:
                    raise ValueError(f"{folder}: control did not change ELF")
                continue
            if audit:
                compiler_tables[folder.name] = _compiler_table(folder, order)
            frozen = compile_frozen_client(folder, "client", _CLIENT)
            clients[branch, order] = (frozen, sha256(frozen.read_bytes()).hexdigest())
            if observe_frozen_client(
                frozen, folder, *(("audit",) if audit else ())
            ) != native(Edit(branch, order, order), audit=audit):
                raise ValueError(f"{folder}: rejected its own client")

    schedule = edits()
    basis = tuple(dict.fromkeys(representative(edit) for edit in schedule))
    reports = {}
    for edit in schedule if audit else basis:
        out = root / f"compare-{edit.name}"
        out.mkdir()
        old = _path(root, edit.right_primary, edit.old)
        new = _path(root, edit.right_primary, edit.new, control=not edit.broken)
        l0 = compare_stripped_cxx(old, new, out, headers=False, expected=1)
        l2 = compare_stripped_cxx(
            old, new, out, headers=True, expected=4 if edit.broken else 0
        )
        diagnostics = l2["changes"]
        expected = {"Root", "Left", "Right", "Diamond"} if edit.broken else set()
        found = {f["symbol"] for f in diagnostics if f["kind"] == "type_vtable_changed"}
        if not expected <= found or (not edit.broken and diagnostics):
            raise ValueError(f"{edit.name}: unexpected L2 findings {diagnostics}")
        if edit.broken:
            root_finding = next(d for d in diagnostics if d["symbol"] == "Root")

            def slots(order: Order) -> str:
                return ", ".join(f"_ZNK4Root{len(m)}{m}Ev" for m in order)

            if (root_finding["old_value"], root_finding["new_value"]) != (
                slots(edit.old),
                slots(edit.new),
            ):
                raise ValueError(
                    f"{edit.name}: L2 did not preserve the Root slot order"
                )
        keys = (
            "kind",
            "symbol",
            "description",
            "old_value",
            "new_value",
            "compatibility_decision",
        )
        reports[edit] = {
            "l0": l0["verdict"],
            "l2": l2["verdict"],
            "diagnostics": [
                {field: d.get(field) for field in keys} for d in diagnostics
            ],
        }

    if audit:
        if any(reports[e] != reports[representative(e)] for e in schedule):
            raise ValueError("a comparison representative lost diagnostic evidence")
        if len({json.dumps(reports[e], sort_keys=True) for e in basis}) != len(basis):
            raise ValueError("comparison representatives have duplicate diagnostics")

    rows = {}
    for edit in schedule:
        candidate = _path(root, edit.right_primary, edit.new, control=not edit.broken)
        client, digest = clients[edit.right_primary, edit.old]
        values = observe_frozen_client(
            client, candidate, *(("audit",) if audit else ())
        )
        if values != native(edit, audit=audit):
            raise ValueError(f"{edit.name}: incorrect native observations {values}")
        compared = edit if audit else representative(edit)
        rows[edit.name] = {
            "native": values,
            "comparison_case": compared.name,
            "client_sha256": digest,
            **reports[compared],
        }
    if any(
        sha256(p.read_bytes()).hexdigest() != digest for p, digest in clients.values()
    ):
        raise ValueError("a frozen client changed during replay")
    return {"rows": rows, "clang_tables": compiler_tables, "provider_hashes": providers}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
