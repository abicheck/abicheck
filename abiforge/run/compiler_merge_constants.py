"""Check GCC mergeable sections, exact ELF, and frozen address observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import Section, SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_merge_constants import MergePolicy, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libmerge_fixture.so"
_LITERAL = b"shared sentinel\0"
_NAMED = "_ZL5named"
_DISTINCT = "_ZL8distinct"
_EXPORTS = {"left_literal", "right_literal", "left_named", "right_named", "other_named"}
_SOURCES = {
    "left": """\
alignas(16) static const unsigned long named[] = {11, 29};
extern "C" const char* left_literal() { return "shared sentinel"; }
extern "C" const unsigned long* left_named() { return named; }
""",
    "right": """\
alignas(16) static const unsigned long named[] = {11, 29};
alignas(16) static const unsigned long distinct[] = {11, 30};
extern "C" const char* right_literal() { return "shared sentinel"; }
extern "C" const unsigned long* right_named() { return named; }
extern "C" const unsigned long* other_named() { return distinct; }
""",
}
_CLIENT = """\
#include <cstring>
extern "C" {
const char* left_literal();
const char* right_literal();
const unsigned long* left_named();
const unsigned long* right_named();
const unsigned long* other_named();
}
int main() {
    const auto* ll = left_literal();
    const auto* rl = right_literal();
    const auto* ln = left_named();
    const auto* rn = right_named();
    const auto* on = other_named();
    if (std::strcmp(ll, "shared sentinel") || std::strcmp(rl, ll) ||
        ln[0] != 11 || ln[1] != 29 || rn[0] != 11 || rn[1] != 29 ||
        on[0] != 11 || on[1] != 30 || on == ln || on == rn)
        return 99;
    return 40 + (ll == rl) + 2 * (ln == rn);
}
"""


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _section(section: Section) -> dict[str, Any]:
    return {
        "name": section.name,
        "merge": bool(section["sh_flags"] & SH_FLAGS.SHF_MERGE),
        "strings": bool(section["sh_flags"] & SH_FLAGS.SHF_STRINGS),
        "entry_size": section["sh_entsize"],
        "alignment": section["sh_addralign"],
    }


def _named(elf: ELFFile) -> dict[str, list[dict[str, Any]]]:
    metadata = elf.get_section_by_name(".symtab")
    if not isinstance(metadata, SymbolTableSection):
        raise ValueError("expected a symbol table with local constant objects")
    result: dict[str, list[dict[str, Any]]] = {}
    for symbol in metadata.iter_symbols():
        if symbol.name not in {_NAMED, _DISTINCT}:
            continue
        section = elf.get_section(symbol["st_shndx"])
        address = symbol["st_value"]
        if (
            symbol["st_info"]["type"] != "STT_OBJECT"
            or symbol["st_info"]["bind"] != "STB_LOCAL"
            or symbol["st_size"] != 16
            or address % 16
        ):
            raise ValueError(f"{symbol.name}: expected a 16-byte aligned local object")
        offset = address - section["sh_addr"]
        values = struct.unpack_from("<QQ", section.data(), offset)
        expected = (11, 29) if symbol.name == _NAMED else (11, 30)
        if values != expected:
            raise ValueError(f"{symbol.name}: unexpected constant contents {values}")
        result.setdefault(symbol.name, []).append(
            {"address": address, "words": values, "section": _section(section)}
        )
    return result


def _object(path: Path, profile: Profile, unit: str) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        named = _named(elf)
        literal_sections = [
            section
            for section in elf.iter_sections()
            if section.name.startswith(".rodata") and _LITERAL in section.data()
        ]
    expected_names = {_NAMED} if unit == "left" else {_NAMED, _DISTINCT}
    if named.keys() != expected_names or len(literal_sections) != 1:
        raise ValueError(f"{profile.name}, {unit}: unexpected constant placement")
    literal = _section(literal_sections[0])
    merges_strings = profile.merge_policy != MergePolicy.NONE
    expected_literal = (
        {
            "name": ".rodata.str1.1",
            "merge": True,
            "strings": True,
            "entry_size": 1,
            "alignment": 1,
        }
        if merges_strings
        else {
            "name": ".rodata",
            "merge": False,
            "strings": False,
            "entry_size": 0,
            "alignment": 1 if profile.separate_data else 16,
        }
    )
    if literal != expected_literal:
        raise ValueError(f"{profile.name}, {unit}: unexpected string section {literal}")
    for name, entries in named.items():
        if profile.separate_data:
            expected_section = f".rodata.{name}"
        elif profile.merge_policy == MergePolicy.ALL:
            expected_section = ".rodata.cst16"
        else:
            expected_section = ".rodata"
        merges_named = profile.merge_policy == MergePolicy.ALL
        expected = {
            "name": expected_section,
            "merge": merges_named,
            "strings": False,
            "entry_size": 16 if merges_named else 0,
            "alignment": 16,
        }
        if len(entries) != 1 or entries[0]["section"] != expected:
            raise ValueError(
                f"{profile.name}, {unit}: unexpected section for {name}: {entries}"
            )
    return {"sha256": _sha(path), "literal_section": literal, "named_objects": named}


def _linked(path: Path, profile: Profile) -> dict[str, Any]:
    symbols = dynamic_symbols(path, "--defined-only")
    if symbols.keys() != _EXPORTS or any(
        fields[0] != "T" for fields in symbols.values()
    ):
        raise ValueError(f"{profile.name}: unexpected exports {symbols}")
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        named = _named(elf)
        rodata = elf.get_section_by_name(".rodata")
        if rodata is None:
            raise ValueError(f"{path}: missing read-only constants")
        literal_copies = rodata.data().count(_LITERAL)
    names = [entry["address"] for entry in named.get(_NAMED, [])]
    distinct = [entry["address"] for entry in named.get(_DISTINCT, [])]
    if (
        len(names) != 2
        or len(distinct) != 1
        or distinct[0] in names
        or (len(set(names)) == 1) != (profile.merge_policy == MergePolicy.ALL)
        or literal_copies != (2 if profile.merge_policy == MergePolicy.NONE else 1)
    ):
        raise ValueError(
            f"{profile.name}: unexpected linked placement {named}, {literal_copies}"
        )
    return {
        "sha256": _sha(path),
        "exports": sorted(symbols),
        "literal_copies": literal_copies,
        "named_addresses": sorted(names),
        "distinct_address": distinct[0],
    }


def _build(
    work: Path, cc: str, profile: Profile
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    work.mkdir(parents=True)
    objects, inspected = [], {}
    for unit, source in _SOURCES.items():
        obj = work / f"{unit}.o"
        compiled = run(
            [
                cc,
                "-std=c++17",
                *profile.flags,
                "-fPIC",
                "-x",
                "c++",
                "-c",
                "-",
                "-o",
                obj,
            ],
            work,
            source,
        )
        if compiled.stdout or compiled.stderr:
            raise ValueError(
                f"{profile.name}, {unit}: unexpected compile diagnostics {compiled}"
            )
        objects.append(obj)
        inspected[unit] = _object(obj, profile, unit)
    lib = work / _LIBRARY
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            *objects,
            "-o",
            lib,
        ],
        work,
    )
    if linked.stdout or linked.stderr:
        raise ValueError(f"{profile.name}: unexpected link diagnostics {linked}")
    return lib, inspected, _linked(lib, profile)


def _freeze(work: Path, cc: str) -> tuple[Path, dict[str, AbiSnapshot], dict[str, int]]:
    controls = {
        "unmerged": Profile("-O0", (), ()),
        "all": Profile("-O2", ("-fmerge-all-constants",), ()),
    }
    libraries = {
        name: _build(work / "baseline" / name, cc, profile)[0]
        for name, profile in controls.items()
    }
    client = work / "client"
    run(
        [
            cc,
            "-O2",
            "-x",
            "c++",
            "-",
            "-x",
            "none",
            libraries["unmerged"],
            "-o",
            client,
        ],
        work,
        _CLIENT,
    )
    if not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client must import all five accessors")
    return (
        client,
        {name: binary_snapshot(lib, "old") for name, lib in libraries.items()},
        {
            name: run_exit_client(client, lib.parent, controls[name].client_exit)
            for name, lib in libraries.items()
        },
    )


def _compare(baselines: dict[str, AbiSnapshot], lib: Path) -> dict[str, Any]:
    target = binary_snapshot(lib, "new")
    result = {}
    for name, old in baselines.items():
        check = CHECKER.judge(old, target)
        if check.verdict != "NO_CHANGE" or check.findings:
            raise ValueError(f"{lib}: unexpected checker result from {name}: {check}")
        result[name] = {"verdict": check.verdict, "findings": []}
    return result


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, linked_only: bool
) -> None:
    observations = {
        name: row["observation"]["linked"] if linked_only else row["observation"]
        for name, row in rows.items()
    }
    for profile, rep in cover.items():
        if (
            profile.name in observations
            and observations[profile.name] != observations[rep.name]
        ):
            raise ValueError(
                f"{profile.name}: constant merge observation differs from {rep.name}"
            )
    expected = {rep.name for rep in cover.values()}
    if len(
        {json.dumps(observations[name], sort_keys=True) for name in expected}
    ) != len(expected):
        raise ValueError(
            "two constant merge representatives produce identical observations"
        )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, linked_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, baselines, controls = _freeze(work, cc)
    joint_cover = minimum_cover()
    linked_cover = minimum_cover(linked_only=True)
    cover = linked_cover if linked_only else joint_cover
    representatives = tuple(dict.fromkeys(cover.values()))
    rows = {}
    for profile in representatives if compact or linked_only else cover:
        directory = work / "profiles" / profile.name
        library, objects, linked = _build(directory, cc, profile)
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {
                "objects": objects,
                "linked": {
                    **linked,
                    "client_exit": run_exit_client(
                        client, directory, profile.client_exit
                    ),
                    "checker": _compare(baselines, library),
                },
            },
        }
    if not linked_only:
        _check_cover(rows, joint_cover, linked_only=False)
    _check_cover(rows, linked_cover, linked_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "linked" if linked_only else "compact" if compact else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                p.name: rep.name for p, rep in joint_cover.items()
            },
            "minimum_replacements": len(set(joint_cover.values())),
            "linked_profile_to_representative": {
                p.name: rep.name for p, rep in linked_cover.items()
            },
            "minimum_linked_replacements": len(set(linked_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--linked", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(
            Path(tmp), args.cc, compact=args.compact, linked_only=args.linked
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
