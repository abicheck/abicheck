# SPDX-License-Identifier: Apache-2.0
"""Keep GCC 14's inherited stack argument distinct from Clang's invisible reference."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_deleted_moves import (
    Mode,
    case_name,
    observations,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.l2_representatives import call_signature
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_GCC = "g++-14"
_TAIL = ", unsigned long" * 6
_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <new>
template<class T, auto Take, auto Make> void check() {
    static_assert(sizeof(T) == 8 && alignof(T) == 8);
    T guard{85};
    const auto arg = Take(T{reinterpret_cast<unsigned long>(&guard)}, &guard, 3, 5, 7, 11, 13, 19);
    T box{23}, extra{29}, last{31};
    alignas(T) unsigned char bytes[sizeof(T)];
    __builtin_memset(bytes, 0, sizeof(bytes));
    asm volatile("" : "+m"(bytes));
    T* placed = new (bytes) T(Make(&box, &extra, &last));
    asm volatile("" : "+m"(bytes));
    unsigned long raw;
    __builtin_memcpy(&raw, bytes, sizeof(raw));
    placed->~T();
    std::printf("%lu %d %lu ", arg, raw == 61, box.word);
}
int main(int argc, char**) {
    if (argc > 1) {
        Derived guard{85};
        std::printf("%lu ", take_derived(Derived{reinterpret_cast<unsigned long>(&guard)},
                                          &guard, 3, 5, 7, 11, 13, 19));
        return 0;
    }
    check<Input, take_base, make_base>();
    check<Derived, take_derived, make_derived>();
}
"""


def _provider(mode: Mode, *, control: bool = False) -> Source:
    copy = "default" if mode == Mode.COPY_AND_MOVE else "delete"
    if mode == Mode.NONTRIVIAL_MOVE_ONLY:
        move = "Input(Input&& other) noexcept : word(other.word) {}"
    else:
        move = "Input(Input&&) noexcept = " + (
            "delete;" if mode == Mode.IMMOVABLE else "default;"
        )
    header = (
        "struct Input { unsigned long word; explicit Input(unsigned long w) noexcept : word(w) {} "
        f"Input(const Input&) = {copy}; {move} }};\n"
        "struct Derived : Input { using Input::Input; };\n"
        f'extern "C" unsigned long take_base(Input, const Input*{_TAIL}) noexcept;\n'
        f'extern "C" unsigned long take_derived(Derived, const Derived*{_TAIL}) noexcept;\n'
        'extern "C" Input make_base(Input*, Input*, Input*) noexcept;\n'
        'extern "C" Derived make_derived(Derived*, Derived*, Derived*) noexcept;\n'
    )
    word = "volatile auto word" if control else "const auto word"
    code = f"""\
#include "api.h"
extern "C" unsigned long take_base(Input v, const Input* guard{_TAIL}) noexcept {{
    {word} = v.word;
    if (word == reinterpret_cast<unsigned long>(guard)) return 1;
    return word == 85 ? 2 : 0;
}}
extern "C" unsigned long take_derived(Derived v, const Derived* guard{_TAIL}) noexcept {{
    {word} = v.word;
    if (word == reinterpret_cast<unsigned long>(guard)) return 1;
    if (word == 85) return 2;
    return word == 13 ? 3 : 0;
}}
extern "C" Input make_base(Input*, Input*, Input*) noexcept {{ return Input{{61}}; }}
extern "C" Derived make_derived(Derived*, Derived*, Derived*) noexcept {{ return Derived{{61}}; }}
"""
    return Source(header, code, is_cxx=True)


def _compile_gcc(folder: Path, mode: Mode, *, control: bool = False) -> str:
    build = _build(folder, _provider(mode, control=control), compiler=_GCC)
    _compile_database(
        folder, "pilot.cpp", [_GCC, *build["flags"], "pilot.cpp", "-o", "libpilot.so"]
    )
    digest: str = build["elf_sha256"]
    return digest


def _compile_clang(folder: Path, mode: Mode) -> dict[str, tuple[str, list[str], bool]]:
    flag = "-Wno-return-type-c-linkage"
    _build(folder, _provider(mode), compiler="clang++", extra_flags=(flag,))
    ir = subprocess.check_output(
        [
            "clang++",
            "-std=c++17",
            "-O2",
            flag,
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
    expected_take = (
        "i64",
        ["ptr" if mode.indirect else "i64", "ptr", *["i64"] * 6],
        False,
    )
    expected_make = (
        ("void", ["ptr"] * 4, True) if mode.indirect else ("i64", ["ptr"] * 3, False)
    )
    expected = {
        "take_base": expected_take,
        "take_derived": expected_take,
        "make_base": expected_make,
        "make_derived": expected_make,
    }
    signatures = {name: call_signature(ir, name) for name in expected}
    if signatures != expected:
        raise ValueError(f"{mode}: unexpected Clang transports {signatures}")
    return signatures


def _header_exit(old: Mode, new: Mode) -> int:
    if old.indirect != new.indirect:
        return 4
    if (old, new) in (
        (Mode.COPY_AND_MOVE, Mode.TRIVIAL_MOVE_ONLY),
        (Mode.NONTRIVIAL_MOVE_ONLY, Mode.IMMOVABLE),
    ):
        return 2
    return 0


_CALL_KINDS = {
    "value_abi_trait_changed",
    "calling_convention_changed",
    "struct_return_convention_changed",
}


def _check_header(report: dict[str, Any], old: Mode, new: Mode) -> None:
    relevant = {
        row["symbol"] for row in report["changes"] if row["kind"] in _CALL_KINDS
    }
    if old.indirect != new.indirect:
        valid = (
            {"take_base", "take_derived"} <= relevant
            and bool({"Input", "make_base"} & relevant)
            and bool({"Derived", "make_derived"} & relevant)
        )
    else:
        valid = not relevant
    if not valid or (old == new and report["changes"]):
        raise ValueError(
            f"{old} → {new}: unexpected call diagnoses {report['changes']}"
        )


def _diagnostics(report: dict[str, Any]) -> list[dict[str, Any]]:
    fields = (
        "kind",
        "symbol",
        "description",
        "old_value",
        "new_value",
        "compatibility_decision",
    )
    return [{key: row.get(key) for key in fields} for row in report["changes"]]


def _compare_pair(
    root: Path, old_mode: Mode, new: Mode, hashes: dict[Path, str]
) -> dict[str, Any]:
    name = case_name(old_mode, new)
    old_dir = root / old_mode
    candidate = root / (new if old_mode != new else f"control-{new}")
    out = root / f"compare-{name}"
    out.mkdir()
    elf = compare_stripped_cxx(
        old_dir,
        candidate,
        out,
        headers=False,
        expected=0 if hashes[old_dir] == hashes[candidate] else 1,
    )
    header = compare_stripped_cxx(
        old_dir, candidate, out, headers=True, expected=_header_exit(old_mode, new)
    )
    _check_header(header, old_mode, new)
    row = {
        "l0": elf["verdict"],
        "l2": header["verdict"],
        "diagnostics": _diagnostics(header),
    }
    if {old_mode, new} == {Mode.NONTRIVIAL_MOVE_ONLY, Mode.IMMOVABLE}:
        source = _compare(
            out,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            expected=_header_exit(old_mode, new),
            operands=(old_dir, candidate),
        )
        if any(f["kind"] in _CALL_KINDS for f in source["changes"]):
            raise ValueError(
                f"{name}: source replay now reports call-transport evidence"
            )
        row["l4_l5"] = source["verdict"]
        row["source_diagnostics"] = _diagnostics(source)
    return row


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    clients = {}
    hashes = {}
    signatures = {}
    for mode in Mode:
        old = root / mode
        control = root / f"control-{mode}"
        hashes[old] = _compile_gcc(old, mode)
        hashes[control] = _compile_gcc(control, mode, control=True)
        if hashes[old] == hashes[control]:
            raise ValueError(f"{mode}: control must change the provider")
        client = compile_frozen_client(old, "client", _CLIENT, compiler=_GCC)
        clients[mode] = (client, sha256(client.read_bytes()).hexdigest())
        if audit:
            signatures[mode] = _compile_clang(root / f"clang-{mode}", mode)

    pairs = tuple((old, new) for old in Mode for new in Mode)
    basis = tuple(dict.fromkeys(representative(*pair) for pair in pairs))
    reports = {
        pair: _compare_pair(root, *pair, hashes) for pair in (pairs if audit else basis)
    }
    mixed = None
    if audit:
        for pair in pairs:
            if reports[pair] != reports[representative(*pair)]:
                raise ValueError(f"{case_name(*pair)}: diagnostic transfer failed")
        if len({json.dumps(reports[pair], sort_keys=True) for pair in basis}) != len(
            basis
        ):
            raise ValueError("diagnostics no longer distinguish all eleven classes")
        mixed_out = root / "mixed-immovable"
        mixed_out.mkdir()
        report = compare_stripped_cxx(
            root / Mode.IMMOVABLE,
            root / f"clang-{Mode.IMMOVABLE}",
            mixed_out,
            headers=True,
            expected=0,
        )
        if any(f["kind"] in _CALL_KINDS for f in report["changes"]):
            raise ValueError(
                "the same-header comparison now reports compiler transport evidence"
            )
        mixed = {"l2": report["verdict"], "diagnostics": _diagnostics(report)}

    rows = {}
    for old_mode, new in pairs:
        name = case_name(old_mode, new)
        candidate = root / (new if old_mode != new else f"control-{new}")
        client, digest = clients[old_mode]
        expected = observations(old_mode, new)
        compact = observe_frozen_client(client, candidate, "derived")
        reference = observe_frozen_client(client, candidate) if audit else None
        clang = observe_frozen_client(client, root / f"clang-{new}") if audit else None
        if compact != expected[3:4] or (
            reference is not None and reference != expected
        ):
            raise ValueError(
                f"{name}: unexpected GCC client results {compact}, {reference}"
            )
        if clang is not None and clang != observations(old_mode, new, clang=True):
            raise ValueError(f"{name}: unexpected mixed-compiler results {clang}")
        compared = (old_mode, new) if audit else representative(old_mode, new)
        rows[name] = {
            "compact": compact,
            "reference": reference,
            "clang_provider": clang,
            "client_sha256": digest,
            "comparison_case": case_name(*compared),
            **reports[compared],
        }
    if any(
        sha256(client.read_bytes()).hexdigest() != digest
        for client, digest in clients.values()
    ):
        raise ValueError("frozen move-only clients changed during replay")
    return {"rows": rows, "clang_signatures": signatures, "mixed_immovable": mixed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="compare diagnostic representatives and query only the inherited argument",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
