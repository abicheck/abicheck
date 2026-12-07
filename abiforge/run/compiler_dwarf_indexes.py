"""Check GCC public-name indexes and strict DWARF using ELF and frozen code."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_dwarf_indexes import (
    DESCRIPTION_OPTIONS,
    INDEX_OPTIONS,
    STRICT_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LIBRARY = "libdwarf_index_fixture.so"
_RECORD = "DebugIndexPacket"
_FUNCTION = "read_index_packet"
_HEADER = """\
#define DEBUG_INDEX_WITNESS_VALUE 37
struct DebugIndexPacket {
#ifdef REORDER_FIELDS
    int right_sentinel;
    int left_sentinel;
#else
    int left_sentinel;
    int right_sentinel;
#endif
    union { int marker; unsigned alternate; };
};
extern "C" int read_index_packet(const DebugIndexPacket*);
"""
_PROVIDER = """\
#include "packet.hpp"
extern "C" int read_index_packet(const DebugIndexPacket* packet) {
    return packet->marker == DEBUG_INDEX_WITNESS_VALUE
        ? packet->left_sentinel * 10 + packet->right_sentinel : 99;
}
"""
_CLIENT = """\
#include "packet.hpp"
int main() {
    const DebugIndexPacket packet{2, 7, {37}};
    return read_index_packet(&packet);
}
"""
_DIE = re.compile(
    r"^\s*<\d+><([\da-f]+)>:[^\n]*?\((DW_TAG_\w+)\)\n(.*?)(?=^\s*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)
_INDEX_ENTRY = re.compile(
    rf"^\s*([\da-f]+)[ \t]+(?:(g,function|g,type)[ \t]+)?({_FUNCTION}|{_RECORD})[ \t]*$",
    re.MULTILINE,
)
_MACRO_SECTIONS = {".debug_macro", ".debug_macinfo"}
_STANDARD_INDEX = {".debug_pubnames", ".debug_pubtypes"}
_GNU_INDEX = {".debug_gnu_pubnames", ".debug_gnu_pubtypes"}


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-g3",
            "-gno-record-gcc-switches",
            *profile.flags,
            "-Q",
            "--help=common",
            "-x",
            "c++",
            "-c",
            "-",
            "-o",
            "/dev/null",
        ],
        work,
        "\n",
    )
    flag_states = {
        STRICT_OPTIONS[0]: profile.strict,
        DESCRIPTION_OPTIONS[0]: profile.describe,
        **{flag: profile.index_option == flag for flag in INDEX_OPTIONS},
    }
    expected = {
        "-gdwarf-": str(profile.version),
        **{
            flag: "[enabled]" if state else "[disabled]"
            for flag, state in flag_states.items()
        },
    }
    actual = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in expected:
            actual[fields[0]] = fields[1]
    if result.stderr or actual != expected:
        raise ValueError(
            f"{profile.name}: unexpected GCC index or strict settings {actual}"
        )
    return actual


def _die_evidence(info_dump: str) -> tuple[dict[str, int], dict[str, int], list[str]]:
    # Match the actual DIE reference of each public index entry.
    die_offsets = {}
    fields = {}
    descriptions: list[str] = []
    for offset, tag, body in _DIE.findall(info_dump):
        name = re.search(
            rf"DW_AT_name\s*:[^\n]*\b({_RECORD}|{_FUNCTION}|left_sentinel|right_sentinel)\s*$",
            body,
            re.MULTILINE,
        )
        if name is None:
            if tag == "DW_TAG_member" and "DW_AT_name" not in body:
                descriptions.extend(
                    re.findall(
                        r"DW_AT_description\s*:[^\n]*\b(D\.\d+)\s*$", body, re.MULTILINE
                    )
                )
            continue
        symbol = name[1]
        if (tag, symbol) in {
            ("DW_TAG_structure_type", _RECORD),
            ("DW_TAG_subprogram", _FUNCTION),
        }:
            die_offsets[symbol] = int(offset, 16)
        if tag == "DW_TAG_member":
            location = re.search(
                r"DW_AT_data_member_location\s*:\s*(?:(\d+)\s*$|[^\n]*DW_OP_plus_uconst:\s*(\d+)\))",
                body,
                re.MULTILINE,
            )
            if location is not None:
                fields[symbol] = int(location[1] or location[2])
    return die_offsets, fields, descriptions


def _index_entries(
    path: Path, dump: str, profile: Profile, die_offsets: dict[str, int]
) -> dict[str, tuple[int, str]]:
    indexed = _INDEX_ENTRY.findall(dump)
    entries = {name: (int(offset, 16), kind) for offset, kind, name in indexed}
    expected_entries = (
        {
            name: (
                offset,
                ("g,type" if name == _RECORD else "g,function")
                if profile.index_kind == "gnu"
                else "",
            )
            for name, offset in die_offsets.items()
        }
        if profile.index_kind
        else {}
    )
    if entries != expected_entries or len(indexed) != len(expected_entries):
        raise ValueError(
            f"{path}: indexed entries {entries} differ from their DIE references"
        )

    return entries


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {
            section.name: section["sh_size"]
            for section in elf.iter_sections()
            if section.name.startswith(".debug_")
        }
    index_sets = {None: set(), "standard": _STANDARD_INDEX, "gnu": _GNU_INDEX}
    expected_indexes = index_sets[profile.index_kind]
    if sections.keys() & (_STANDARD_INDEX | _GNU_INDEX) != expected_indexes or (
        sections.keys() & _MACRO_SECTIONS != {profile.macro_section}
    ):
        raise ValueError(f"{path}: unexpected index or macro sections {sections}")

    inspected = run(
        [
            "readelf",
            "--debug-dump=info",
            "--debug-dump=macro",
            "--debug-dump=pubnames",
            "--debug-dump=pubtypes",
            path,
        ],
        path.parent,
    )
    if inspected.stderr:
        raise ValueError(
            f"{path}: unexpected GNU readelf diagnostics {inspected.stderr}"
        )
    dump = inspected.stdout
    # Public-name tables and macro units also have version lines.
    info = re.split(r"^Contents of the \S+ section:", dump, flags=re.MULTILINE)
    info_dump = next(
        (block for block in info if "Compilation Unit @ offset" in block), ""
    )
    versions = re.findall(r"^\s+Version:\s+(\d+)\s*$", info_dump, re.MULTILINE)
    if versions != [str(profile.version)]:
        raise ValueError(f"{path}: unexpected compilation unit versions {versions}")

    die_offsets, fields, descriptions = _die_evidence(info_dump)
    expected_fields = {
        "left_sentinel": 4 if swapped else 0,
        "right_sentinel": 0 if swapped else 4,
    }
    if fields != expected_fields or die_offsets.keys() != {_RECORD, _FUNCTION}:
        raise ValueError(
            f"{path}: unexpected field offsets {fields} or public DIEs {die_offsets}"
        )

    entries = _index_entries(path, dump, profile, die_offsets)
    marker = set(
        re.findall(
            r"macro\s*:\s*DEBUG_INDEX_WITNESS_VALUE\s+(\d+)\s*$", dump, re.MULTILINE
        )
    )
    if len(descriptions) != int(profile.emits_description) or marker != {"37"}:
        raise ValueError(
            f"{path}: unexpected descriptions {descriptions} or macro witness {marker}"
        )
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "sections": sections,
        "dwarf_version": profile.version,
        "die_offsets": die_offsets,
        "index_entries": entries,
        "field_offsets": fields,
        "descriptions": descriptions,
        "macro_marker": 37,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-g3",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/dwarf-indexes",
            *profile.flags,
            "-fPIC",
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.cpp",
            "-o",
            obj,
        ],
        work,
    )
    if compiled.stdout or compiled.stderr:
        raise ValueError(f"{obj}: unexpected compile diagnostics {compiled}")
    library = directory / _LIBRARY
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            obj,
            "-o",
            library,
        ],
        work,
    )
    if (
        linked.stdout
        or linked.stderr
        or dynamic_symbols(library, "--defined-only").keys() != {_FUNCTION}
    ):
        raise ValueError(f"{library}: unexpected link diagnostics or exports {linked}")
    return library, {
        "object": _inspect(obj, profile, swapped=swapped),
        "linked": _inspect(library, profile, swapped=swapped),
    }


def _compare(old: Path, new: Path) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    expected = [
        ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
    ]
    if result.verdict != "BREAKING" or findings != expected:
        raise ValueError(f"{new}: unexpected checker outcome {result}")
    return {"verdict": result.verdict, "findings": findings}


def _public_controls(work: Path) -> dict[str, Any]:
    def library(profile: Profile, side: str) -> Path:
        return work / "profiles" / profile.name / side / _LIBRARY

    standard = Profile(4, ("-gpubnames",), (), ())
    gnu = Profile(4, ("-ggnu-pubnames",), (), ("-gdescribe-dies",))
    strict = Profile(2, (), ("-gstrict-dwarf",), ())
    controls = (
        ("standard_to_gnu", standard, gnu, "original"),
        ("gnu_layout_change", gnu, gnu, "swapped"),
        ("strict_layout_change", strict, strict, "swapped"),
    )
    out = work / "public-controls"
    out.mkdir()
    observations = {}
    for name, left, right, side in controls:
        result = abicheck_cli.run(
            library(left, "original"),
            library(right, side),
            out,
            headers=None,
            stem=name,
            timeout=60,
        )
        if not result.reports:
            raise ValueError(f"{name}: public comparison did not produce a report")
        report = abicheck_cli.parse((out / result.reports["report"]).read_text())
        observations[name] = {
            "exit": result.steps[-1].exit,
            "verdict": report["verdict"],
            "changes": sorted(change["kind"] for change in report["changes"]),
        }
    return observations


def _check_cover(
    rows: dict[str, Any], cover: dict[Profile, Profile], *, artifacts_only: bool
) -> None:
    key = "artifact_observation" if artifacts_only else "observation"
    for profile, rep in cover.items():
        if profile.name in rows and rows[profile.name][key] != rows[rep.name][key]:
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    reps = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in reps}) != len(reps):
        raise ValueError("two compact profiles have identical observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "provider.cpp").write_text(_PROVIDER)
    (work / "client.cpp").write_text(_CLIENT)
    baseline, _ = _build(work, work / "baseline", cc, Profile(4, (), (), ()))
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if _FUNCTION not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client must import the packet accessor")
    old_client = run_exit_client(client, baseline.parent, 27)

    joint = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        compiler_settings = _query(work, cc, profile)
        directory = work / "profiles" / profile.name
        old, before = _build(work, directory / "original", cc, profile)
        new, after = _build(work, directory / "swapped", cc, profile, swapped=True)
        observation = {
            "original": before,
            "swapped": after,
            "client": {
                "original": run_exit_client(client, old.parent, 27),
                "swapped": run_exit_client(client, new.parent, 72),
            },
            "checker": _compare(old, new),
        }
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {"compiler_settings": compiler_settings, **observation},
            "artifact_observation": observation,
        }

    if not artifacts_only:
        _check_cover(rows, joint, artifacts_only=False)
    _check_cover(rows, artifact_cover, artifacts_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "original_client": old_client,
            "public_comparisons": _public_controls(work),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifact_cover.items()
            },
            "minimum_artifact_replacements": len(set(artifact_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, compact=args.compact, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
