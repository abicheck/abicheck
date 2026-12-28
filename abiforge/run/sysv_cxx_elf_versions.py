# SPDX-License-Identifier: Apache-2.0
"""Replay frozen C++ clients across GNU symbol version replacements."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.gnuversions import GNUVerNeedSection

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_elf_versions import (
    DUAL_1,
    PROVIDERS,
    RELEASED,
    SYMBOL,
    VERSIONS,
    Provider,
    case_name,
    cases,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_abi_l2_elf_versions import remove_elf_section_table
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = "struct Reader { int seed; int read() const; };\n"
_LINKED = r"""
#include "api.h"
#include <cstdio>
int main() { Reader r{5}; std::printf("%d\n", r.read()); }
"""
_LOOKUP = r"""
#include "api.h"
#include <cstdio>
#include <dlfcn.h>
int main() {
    void* library = dlopen("./libpilot.so", RTLD_NOW | RTLD_LOCAL);
    if (!library) return 98;
    using Entry = int (*)(const Reader*);
    auto current = reinterpret_cast<Entry>(dlsym(library, "_ZNK6Reader4readEv"));
    if (!current) return 99;
    Reader r{5};
    std::printf("%d\n", current(&r));
    dlclose(library);
}
"""


def _build_provider(folder: Path, provider: Provider, *, control: bool = False) -> None:
    script = folder.with_suffix(".map")
    definitions = []
    for version in provider.nodes:
        binding = f"global: {SYMBOL}; " if version in provider.bindings else ""
        hidden = "local: *; " if version == provider.nodes[-1] else ""
        definitions.append(f"READER_{version} {{ {binding}{hidden}}};\n")
    script.write_text("".join(definitions), encoding="utf-8")
    implementations = []
    for version in provider.bindings:
        alias = "@@" if version == provider.default else "@"
        bias = 17 if version == 1 else 29
        body = (
            f"volatile int seed = self->seed; return seed + {bias};"
            if control
            else f"return self->seed + {bias};"
        )
        implementations.append(
            f'extern "C" int impl_{version}(const Reader* self) {{ {body} }}\n'
            f'__asm__(".symver impl_{version},{SYMBOL}{alias}READER_{version}");\n'
        )
    source = Source(
        _HEADER, '#include "api.h"\n' + "".join(implementations), is_cxx=True
    )
    _build(folder, source, extra_flags=(f"-Wl,--version-script={script}",))
    _check_version_tables(folder / "libpilot.so", provider)


def weaken_version_need(
    source: Path, target: Path, soname: str, version: str
) -> dict[str, int]:
    """Change only the low byte of a known little-endian Vernaux flags field."""
    weak_flag = 0x2
    offsets = []
    with source.open("rb") as binary:
        elf = ELFFile(binary)
        section = elf.get_section_by_name(".gnu.version_r")
        if (
            not elf.little_endian
            or elf.elfclass != 64
            or not isinstance(section, GNUVerNeedSection)
        ):
            raise ValueError(
                f"{source}: expected a little-endian ELF64 version need section"
            )
        # Elf64_Vernaux begins with a 32-bit hash, then a 16-bit flags field.
        start = int(section["sh_offset"])
        need_offset = start
        for need, entries in section.iter_versions():
            aux_offset = need_offset + need.entry.vn_aux
            for entry in entries:
                if need.name == soname and entry.name == version:
                    if entry.entry.vna_flags != 0:
                        raise ValueError(f"{source}: expected a hard version need")
                    offsets.append(aux_offset + 4)
                aux_offset += entry.entry.vna_next
            need_offset += need.entry.vn_next
        end = start + int(section["sh_size"])
    if len(offsets) != 1 or not start <= offsets[0] <= end - 2:
        raise ValueError(
            f"{source}: expected one bounded {soname}/{version} flags field"
        )
    before = source.read_bytes()
    rewritten = bytearray(before)
    offset = offsets[0]
    if struct.unpack_from("<H", before, offset) != (0,):
        raise ValueError(f"{source}: unexpected raw vna_flags")
    struct.pack_into("<H", rewritten, offset, weak_flag)
    if (
        before[:offset] != rewritten[:offset]
        or before[offset + 1 :] != rewritten[offset + 1 :]
    ):
        raise ValueError(f"{source}: modification extends beyond vna_flags")
    target.write_bytes(rewritten)
    return {"file_offset": offset, "old_flags": 0, "new_flags": weak_flag}


def _readelf(binary: Path, option: str) -> str:
    return subprocess.check_output(
        ["readelf", option, "--wide", binary],
        text=True,
        timeout=30,
        env={**os.environ, "LC_ALL": "C"},
    )


def _check_version_tables(binary: Path, provider: Provider) -> None:
    symbols = _readelf(binary, "--dyn-syms")
    versioned = set(re.findall(rf"\b{SYMBOL}@{{1,2}}READER_[12]\b", symbols))
    expected = {
        f"{SYMBOL}{'@@' if i == provider.default else '@'}READER_{i}"
        for i in provider.bindings
    }
    nodes = {
        int(n)
        for n in re.findall(
            r"Name: READER_([12])\b", _readelf(binary, "--version-info")
        )
    }
    if versioned != expected or nodes != set(provider.nodes):
        raise ValueError(
            f"{provider.name}: unexpected ELF definitions {nodes}, {versioned}"
        )


def _check_link(binary: Path, version: int) -> None:
    if f"{SYMBOL}@READER_{version}" not in _readelf(binary, "--dyn-syms"):
        raise ValueError(
            f"{binary}: linked caller lacks the expected version requirement"
        )


def _observe(
    binary: Path, candidate: Path, version: int, provider: Provider
) -> tuple[str, int]:
    run = subprocess.run(
        [binary],
        cwd=candidate,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "LC_ALL": "C"},
    )
    expected = provider.outcome(version)
    match expected:
        case ("value", value):
            valid = (
                run.returncode == 0
                and run.stdout.strip() == str(value)
                and not run.stderr
            )
        case ("missing-node", code):
            valid = (
                run.returncode == code
                and not run.stdout
                and f"version `READER_{version}' not found" in run.stderr
            )
        case ("missing-binding", code):
            valid = (
                run.returncode == code
                and not run.stdout
                and f"undefined symbol: {SYMBOL}, version READER_{version}"
                in run.stderr
            )
        case _:
            raise ValueError(f"unexpected model outcome {expected}")
    if not valid:
        raise ValueError(
            f"{provider.name}/READER_{version}: observed exit {run.returncode}, {run.stdout!r}, {run.stderr!r}"
        )
    return expected


def _compare_pair(
    old: Provider, new: Provider, providers: Path, root: Path
) -> dict[str, Any]:
    candidate = providers / (new.name if old != new else f"control-{new.name}")
    directory = root / f"compare-{case_name(old, new)}"
    directory.mkdir()
    report = compare_stripped_cxx(
        providers / old.name,
        candidate,
        directory,
        headers=False,
        expected=1 if new in RELEASED else 4,
        unconfirmed_kinds=("symbol_version_alias_changed",)
        if old != new and new in RELEASED
        else (),
    )
    required: set[tuple[str, str]] = set()
    if old != new:
        if new in RELEASED:
            required.add(("symbol_version_alias_changed", SYMBOL))
        else:
            required.add(("symbol_moved_version_node", SYMBOL))
            required.update(
                ("symbol_version_node_removed", f"READER_{i}")
                for i in VERSIONS
                if i not in new.nodes
            )
    findings = {(f["kind"], f["symbol"]) for f in report["changes"]}
    if findings != required or len(findings) != len(report["changes"]):
        raise ValueError(
            f"{case_name(old, new)}: unexpected version diagnostics {report['changes']}"
        )
    keys = (
        "kind",
        "symbol",
        "description",
        "old_value",
        "new_value",
        "compatibility_decision",
    )
    return {
        "l0": report["verdict"],
        "diagnostics": [{key: f.get(key) for key in keys} for f in report["changes"]],
    }


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    schedule = cases()
    basis = tuple(dict.fromkeys(representative(*pair) for pair in schedule))
    for provider in PROVIDERS:
        _build_provider(root / provider.name, provider)
    for provider in RELEASED:
        _build_provider(root / f"control-{provider.name}", provider, control=True)
    clients = {
        profile.default: compile_frozen_client(root / profile.name, "client", _LINKED)
        for profile in RELEASED
    }
    for version, client in clients.items():
        _check_link(client, version)
    lookup = compile_frozen_client(
        root / DUAL_1.name, "lookup", _LOOKUP, extra_flags=("-ldl",)
    )
    digests = {
        file: sha256(file.read_bytes()).hexdigest()
        for file in (*clients.values(), lookup)
    }
    scans = {
        pair: _compare_pair(*pair, root, root)
        for pair in (schedule if audit else basis)
    }
    sectionless = root / "sectionless"
    if audit:
        for pair in schedule:
            if scans[pair] != scans[representative(*pair)]:
                raise ValueError(f"{case_name(*pair)}: diagnostic transfer failed")
        if len({json.dumps(scans[pair], sort_keys=True) for pair in basis}) != len(
            basis
        ):
            raise ValueError("ELF reports no longer distinguish all diagnostic classes")
        sectionless.mkdir()
        for original in (
            path for path in root.iterdir() if (path / "libpilot.so").is_file()
        ):
            candidate = sectionless / original.name
            candidate.mkdir()
            binary = candidate / "libpilot.so"
            shutil.copyfile(original / "libpilot.so", binary)
            remove_elf_section_table(binary)
        for pair in basis:
            if _compare_pair(*pair, sectionless, sectionless) != scans[pair]:
                raise ValueError(
                    f"{case_name(*pair)}: sectionless ELF diagnostic drift"
                )

    rows = {}
    for old, new in schedule:
        name = case_name(old, new)
        folder = new.name if old != new else f"control-{new.name}"
        actual = tuple(_observe(clients[i], root / folder, i, new) for i in VERSIONS)
        default = observe_frozen_client(lookup, root / folder)
        if default != (new.outcome(new.default)[1],):
            raise ValueError(f"{name}: unexpected default lookup {default}")
        if audit:
            sectionless_linked = tuple(
                _observe(clients[i], sectionless / folder, i, new) for i in VERSIONS
            )
            if actual != sectionless_linked or default != observe_frozen_client(
                lookup, sectionless / folder
            ):
                raise ValueError(f"{name}: sectionless ELF loader behavior changed")
        compared = (old, new) if audit else representative(old, new)
        rows[name] = {
            "linked": actual,
            "default": default[0],
            "old_default": old.outcome(old.default)[1],
            "comparison_case": case_name(*compared),
            **scans[compared],
        }
    if any(
        sha256(file.read_bytes()).hexdigest() != digest
        for file, digest in digests.items()
    ):
        raise ValueError("a frozen version consumer changed during replay")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact",
        action="store_true",
        help="compare diagnostic representatives without the sectionless audit",
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    rows = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
