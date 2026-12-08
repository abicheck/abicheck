"""Check GCC inline visibility, GNU-unique binding and glibc storage sharing."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.inline_storage_options import (
    BASELINE,
    INLINE,
    STATIC,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

_PROVIDER = """
inline __attribute__((noinline)) int* storage() {
    static int value;
    return &value;
}
extern "C" __attribute__((visibility("default"))) int* exposed() { return storage(); }
extern "C" __attribute__((visibility("default"))) int release_id() { return RELEASE_ID; }
"""
_CLIENT = """
#include <cstdio>
#include <cstring>
#include <dlfcn.h>

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    int old_scope = std::strcmp(argv[1], "global") == 0 ? RTLD_GLOBAL : RTLD_LOCAL;
    void* old_lib = dlopen(argv[2], RTLD_NOW | old_scope);
    void* new_lib = dlopen(argv[3], RTLD_NOW | RTLD_LOCAL);
    if (!old_lib || !new_lib) return 3;
    auto old_id = reinterpret_cast<int (*)()>(dlsym(old_lib, "release_id"));
    auto new_id = reinterpret_cast<int (*)()>(dlsym(new_lib, "release_id"));
    auto old_address = reinterpret_cast<int* (*)()>(dlsym(old_lib, "exposed"));
    auto new_address = reinterpret_cast<int* (*)()>(dlsym(new_lib, "exposed"));
    if (!old_id || !new_id || !old_address || !new_address) return 4;
    int* old_value = old_address();
    int* new_value = new_address();
    if (!old_value || !new_value || *old_value || *new_value) return 5;
    *old_value = 43;
    std::printf("%d %d %d %d\\n", old_id(), new_id(), old_value == new_value, *new_value);
}
"""


def _build(directory: Path, cc: str, profile: Profile, release: int) -> Path:
    directory.mkdir(parents=True)
    library = directory / "libinline_probe.so"
    run(
        [
            cc,
            "-std=c++17",
            *profile.flags(),
            f"-DRELEASE_ID={release}",
            "-fPIC",
            "-shared",
            "-s",
            "-Wl,-soname,libinline_probe.so",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        directory,
        _PROVIDER,
    )
    return library


def _observe_exports(library: Path, profile: Profile) -> dict[str, tuple[str, str]]:
    bindings = {
        name: fields[0]
        for name, fields in dynamic_symbols(library, "--defined-only").items()
    }
    with library.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".dynsym")
        if not isinstance(table, SymbolTableSection):
            raise ValueError(f"{profile.name}: no ELF dynamic symbol table")
        symbols = {
            sym.name: (bindings[sym.name], sym["st_other"]["visibility"])
            for sym in table.iter_symbols()
            if sym.name in bindings
        }
    inline, static, visibility = profile.exports()
    expected = {"exposed": ("T", "STV_DEFAULT"), "release_id": ("T", "STV_DEFAULT")}
    visibility_name = f"STV_{visibility.upper()}"
    if inline:
        expected[INLINE] = ("W", visibility_name)
    if static != "absent":
        expected[STATIC] = ({"unique": "u", "weak": "V"}[static], visibility_name)
    if symbols.keys() != bindings.keys() or symbols != expected:
        raise ValueError(
            f"{profile.name}: expected ELF exports {expected}, got {symbols}"
        )
    return symbols


def _observe_client(
    client: Path, old: Path, new: Path, profile: Profile, *, release: int
) -> dict[str, bool]:
    shares = {}
    for scope, expected_share in zip(
        ("local", "global"), profile.shares_storage(), strict=True
    ):
        result = run(
            ["env", "-i", "LC_ALL=C", client, scope, old, new], new.parent, check=False
        )
        expected = (17, release, int(expected_share), 43 if expected_share else 0)
        if (
            result.returncode
            or result.stderr
            or result.stdout.split() != list(map(str, expected))
        ):
            raise ValueError(
                f"{profile.name}: old {scope}, expected {expected}, got {result.returncode}: {result.stdout!r} {result.stderr!r}"
            )
        shares[scope] = result.stdout.split()[2] == "1"
    return shares


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    cover = minimum_cover()
    client_cover = minimum_cover(clients_only=True)
    selected = tuple(dict.fromkeys(cover.values()))
    old = _build(work / "old", cc, BASELINE, 17)
    client = work / "client"
    run([cc, "-std=c++17", "-x", "c++", "-", "-ldl", "-o", client], work, _CLIENT)
    _observe_exports(old, BASELINE)
    previous = binary_snapshot(old, "old")
    rows = {}
    for profile in selected if compact else cover:
        new = _build(work / profile.name, cc, profile, 73)
        exports = _observe_exports(new, profile)
        sharing = _observe_client(client, old, new, profile, release=73)
        judgement = CHECKER.judge(previous, binary_snapshot(new, "new"))
        inline, static, visibility = profile.exports()
        expected = []
        if not inline:
            expected.append((INLINE, "FUNC_REMOVED_ELF_ONLY", "BREAKING"))
        elif visibility == "protected":
            expected.append(
                (INLINE, "FUNC_VISIBILITY_PROTECTED_CHANGED", "COMPATIBLE_WITH_RISK")
            )
        if static == "absent":
            expected.append((STATIC, "VAR_REMOVED_ELF_ONLY", "BREAKING"))
        elif static == "weak":
            expected.append(
                (STATIC, "SYMBOL_BINDING_LOST_UNIQUE", "COMPATIBLE_WITH_RISK")
            )
        if visibility == "protected":
            expected.append(
                (STATIC, "PROTECTED_VISIBILITY_CHANGED", "COMPATIBLE_WITH_RISK")
            )
        attributed = [
            (f.symbol, f.kind, f.impact)
            for f in judgement.findings
            if f.symbol in (INLINE, STATIC)
        ]
        if sorted(attributed) != sorted(expected):
            raise ValueError(
                f"{profile.name}: expected ELF finding attribution {expected}, got {attributed}"
            )
        verdict = (
            "BREAKING"
            if not inline
            else "COMPATIBLE_WITH_RISK"
            if expected
            else "NO_CHANGE"
        )
        if judgement.verdict != verdict:
            raise ValueError(
                f"{profile.name}: expected {verdict}, got {judgement.verdict}"
            )
        rows[profile.name] = {
            "flags": profile.flags(),
            "exports": exports,
            "sharing": sharing,
            "verdict": judgement.verdict,
            "findings": sorted(
                (f.kind, f.symbol, f.impact) for f in judgement.findings
            ),
        }

    for profile in selected if compact else cover:
        row = rows[profile.name]
        anchor = rows[cover[profile].name]
        if any(
            row[key] != anchor[key]
            for key in ("exports", "sharing", "verdict", "findings")
        ):
            raise ValueError(
                f"{profile.name}: observations differ from {cover[profile].name}"
            )
        if row["sharing"] != rows[client_cover[profile].name]["sharing"]:
            raise ValueError(
                f"{profile.name}: sharing differs from {client_cover[profile].name}"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(selected),
            "profile_to_client_representative": {
                p.name: rep.name for p, rep in client_cover.items()
            },
            "minimum_client_replacements": len(set(client_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
