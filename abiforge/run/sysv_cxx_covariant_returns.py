# SPDX-License-Identifier: Apache-2.0
"""Freeze qualified and virtual callers of an Itanium covariant override."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_covariant_returns import (
    Layout,
    case_name,
    cases,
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

_METHOD = "_ZN7Factory6selectEb"
_FUNCTIONS = (
    _METHOD,
    "_ZN4View6selectEb",
    "_ZNK3Pad3tagEv",
    "_ZNK5Token5valueEv",
    "factory",
    "view",
    "payload",
    "token",
    "take_receiver_match",
)
_CLIENT = r"""
#include "api.h"
#include <cstdint>
#include <cstdio>
#include <type_traits>
template<class T> const void* declared_target() {
    if constexpr (std::is_same_v<T, Payload*>) return payload();
    else return token();
}
int main(int argc, char**) {
    Factory* object = factory();
    const auto returned = object->Factory::select(false);
    // Only compare addresses through void*. A replacement can return the
    // other subobject, which this old caller must not dereference.
    const int direct = static_cast<const void*>(returned) == declared_target<decltype(object->Factory::select(false))>();
    std::printf("%d ", direct);
    if (argc > 1) {
        const int direct_this = take_receiver_match();
        View* base = view();
        const auto self_delta = reinterpret_cast<std::uintptr_t>(base) -
                                reinterpret_cast<std::uintptr_t>(object);
        const Token* result = base->select(false);
        const int base_this = take_receiver_match();
        const auto result_delta = reinterpret_cast<std::uintptr_t>(result) -
                                  reinterpret_cast<std::uintptr_t>(payload());
        const int base_ok = result == token();
        const int null_ok = base->select(true) == nullptr;
        const int null_this = take_receiver_match();
        std::printf("%d %lu %lu %d %d %d %d\n", direct_this,
                    static_cast<unsigned long>(self_delta), static_cast<unsigned long>(result_delta),
                    base_ok, base_this, null_ok, null_this);
    }
}
"""


def _provider(layout: Layout, *, control: bool = False) -> Source:
    local = '__attribute__((visibility("hidden")))'
    exported = '__attribute__((visibility("default")))'
    receiver = {
        "primary": "View, Pad",
        "secondary": "Pad, View",
        "virtual": "Pad, virtual View",
    }[layout.receiver]
    result = {
        "primary": "Token, Pad",
        "secondary": "Pad, Token",
        "virtual": "Pad, virtual Token",
    }[layout.result]
    returned = layout.result_type
    header = (
        f"struct {local} Pad {{ {exported} virtual int tag() const; unsigned long word; }};\n"
        f"struct {local} Token {{ {exported} virtual int value() const; unsigned long number; }};\n"
        f"struct {local} View {{ {exported} virtual Token* select(bool); unsigned long state; }};\n"
        f"struct {local} Payload : {result} {{}};\n"
        f"struct {local} Factory : {receiver} {{ {exported} {returned}* select(bool) override; }};\n"
        f'extern "C" {exported} Factory* factory();\n'
        f'extern "C" {exported} View* view();\n'
        f'extern "C" {exported} Payload* payload();\n'
        f'extern "C" {exported} Token* token();\n'
        'extern "C" int take_receiver_match();\n'
    )
    decision = "volatile bool absent" if control else "const bool absent"
    implementation = f"""\
#include "api.h"
int Pad::tag() const {{ return 7; }}
int Token::value() const {{ return 29; }}
Token* View::select(bool) {{ return nullptr; }}
static Factory supplier;
static Payload result;
static const Factory* seen;
{returned}* Factory::select(bool nil) {{
    seen = this;
    {decision} = nil;
    return absent ? nullptr : &result;
}}
extern "C" Factory* factory() {{ return &supplier; }}
extern "C" View* view() {{ return &supplier; }}
extern "C" Payload* payload() {{ return &result; }}
extern "C" Token* token() {{ return &result; }}
extern "C" int take_receiver_match() {{
    const bool matches = seen == &supplier;
    seen = nullptr;
    return matches;
}}
"""
    return Source(header, implementation, is_cxx=True)


def _build_provider(folder: Path, layout: Layout, *, control: bool = False) -> str:
    script = folder.with_suffix(".map")
    script.write_text("{ global: " + "; ".join(_FUNCTIONS) + "; local: *; };\n")
    build = _build(
        folder,
        _provider(layout, control=control),
        extra_flags=(f"-Wl,--version-script={script}",),
    )
    table = subprocess.check_output(
        ["nm", "-D", "--defined-only", "-P", folder / "libpilot.so"],
        text=True,
        timeout=30,
    )
    exports = {line.split()[0] for line in table.splitlines()}
    if exports != set(_FUNCTIONS):
        raise ValueError(f"{folder}: unexpected dynamic exports {exports}")
    digest: str = build["elf_sha256"]
    return digest


def _compiler_thunks(folder: Path, layout: Layout) -> list[str]:
    subprocess.run(
        ["clang++", "-std=c++17", "-O2", "-fPIC", "-c", "pilot.cpp", "-o", "clang.o"],
        cwd=folder,
        check=True,
        capture_output=True,
        timeout=30,
    )
    table = subprocess.check_output(
        ["nm", "--defined-only", "-P", folder / "clang.o"], text=True, timeout=30
    )
    thunks = sorted(
        name
        for line in table.splitlines()
        if (name := line.split()[0]).startswith("_ZT")
        and name.endswith("Factory6selectEb")
    )
    if (layout.thunk is not None and layout.thunk not in thunks) or (
        layout.thunk is None and thunks
    ):
        raise ValueError(f"{layout.name}: no matching adjustment in Clang {thunks}")
    return thunks


def _compare_pair(
    root: Path, old: Layout, new: Layout, hashes: dict[Path, str]
) -> dict[str, Any]:
    name = case_name(old, new)
    candidate = root / (new.name if old != new else f"control-{new.name}")
    out = root / f"compare-{name}"
    out.mkdir()
    equal_elf = hashes[root / old.name] == hashes[candidate]
    elf = compare_stripped_cxx(
        root / old.name, candidate, out, headers=False, expected=0 if equal_elf else 1
    )
    narrowing = old != new and new.derived_return and new.result == "primary"
    header = compare_stripped_cxx(
        root / old.name,
        candidate,
        out,
        headers=True,
        expected=0 if narrowing or old == new else 4,
    )
    changes = header["changes"]
    kind = "func_return_covariant_narrowed" if narrowing else "func_return_changed"
    required = (
        []
        if old == new
        else [(kind, _METHOD, f"{old.result_type} *", f"{new.result_type} *")]
    )
    observed = [
        (f["kind"], f["symbol"], f.get("old_value"), f.get("new_value"))
        for f in changes
    ]
    if observed != required or elf["changes"]:
        raise ValueError(f"{name}: unexpected return findings {changes}")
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
        "diagnostics": [{key: f.get(key) for key in keys} for f in changes],
    }


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    schedule = cases()
    layouts = tuple(dict.fromkeys(old for old, _ in schedule))
    clients = {}
    hashes = {}
    thunks = {}
    for layout in layouts:
        old_dir = root / layout.name
        control = root / f"control-{layout.name}"
        hashes[old_dir] = _build_provider(old_dir, layout)
        hashes[control] = _build_provider(control, layout, control=True)
        if hashes[old_dir] == hashes[control]:
            raise ValueError(f"{layout.name}: control must change the ELF")
        client = compile_frozen_client(old_dir, "client", _CLIENT)
        clients[layout] = (client, sha256(client.read_bytes()).hexdigest())
        if audit:
            thunks[layout.name] = _compiler_thunks(old_dir, layout)
        native = observe_frozen_client(client, old_dir, *(("audit",) if audit else ()))
        expected = observations(layout, layout)
        if native != (expected if audit else expected[:1]):
            raise ValueError(f"{layout.name}: unexpected original values {native}")

    basis = tuple(dict.fromkeys(representative(*pair) for pair in schedule))
    reports = {
        pair: _compare_pair(root, *pair, hashes)
        for pair in (schedule if audit else basis)
    }
    if audit:
        for pair in schedule:
            if reports[pair] != reports[representative(*pair)]:
                raise ValueError(f"{case_name(*pair)}: diagnostic transfer failed")
        if len({json.dumps(reports[pair], sort_keys=True) for pair in basis}) != len(
            basis
        ):
            raise ValueError("diagnostics no longer distinguish the transition classes")

    rows = {}
    for old, new in schedule:
        candidate = root / (new.name if old != new else f"control-{new.name}")
        client, digest = clients[old]
        native = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        expected = observations(old, new)
        name = case_name(old, new)
        if native != expected[:1] or (reference is not None and reference != expected):
            raise ValueError(
                f"{name}: unexpected frozen return values {native}, {reference}"
            )
        compared = (old, new) if audit else representative(old, new)
        rows[name] = {
            "compact": native,
            "reference": reference,
            "comparison_case": case_name(*compared),
            "client_sha256": digest,
            **reports[compared],
        }
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("a frozen covariant-return client changed during replay")
    return {"rows": rows, "clang_thunks": thunks}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="compare diagnostic representatives and query the qualified return",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    report = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
