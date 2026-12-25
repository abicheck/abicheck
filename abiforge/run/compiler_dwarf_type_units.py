"""Replay GCC type-unit packaging and debug strings against a frozen layout client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_dwarf_type_units import (
    RECORD_OPTIONS,
    STRING_OPTIONS,
    TYPE_OPTIONS,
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

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libdebug_fixture.so"
_PACKET = "abi_fixture::MergedDebugPacket"
_EXPORTS = {"read_left", "read_right"}
_HEADER = """\
namespace abi_fixture {
struct MergedDebugPacket {
#ifdef REORDER_FIELDS
    int right_sentinel;
    int left_sentinel;
#else
    int left_sentinel;
    int right_sentinel;
#endif
};
}
extern "C" int read_left(const abi_fixture::MergedDebugPacket*);
extern "C" int read_right(const abi_fixture::MergedDebugPacket*);
"""
_CLIENT = """\
#include "packet.hpp"
int main() {
    const abi_fixture::MergedDebugPacket packet{11, 29};
    const int left = read_left(&packet), right = read_right(&packet);
    if (left == 11 && right == 29) return 61;
    if (left == 29 && right == 11) return 62;
    return 99;
}
"""
_FIELD = re.compile(
    r"DW_AT_name[^\n]+\b(left_sentinel|right_sentinel)\s*\n"
    r"(?:[^\n]+\n){0,7}?[^\n]+DW_AT_data_member_location\s*:"
    r"\s*(?:\([^\n]+\)\s*)?(\d+)\s*$",
    re.MULTILINE,
)


def _compiler_settings(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    expected = {
        "-gdwarf-": str(profile.version),
        TYPE_OPTIONS[0]: "[enabled]" if profile.type_units else "[disabled]",
        STRING_OPTIONS[0]: "[enabled]" if profile.merge_strings else "[disabled]",
        RECORD_OPTIONS[0]: "[enabled]" if profile.record_switches else "[disabled]",
    }
    result = run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-g",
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
    settings = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if fields and fields[0] in expected:
            settings[fields[0]] = " ".join(fields[1:])
    if result.stderr or settings != expected:
        raise ValueError(
            f"{profile.name}: unexpected compiler settings {settings}, {result.stderr}"
        )
    return settings


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        section = elf.get_section_by_name(".debug_str")
        strings = (
            None
            if section is None
            else {
                "merge": bool(section["sh_flags"] & SH_FLAGS.SHF_MERGE),
                "strings": bool(section["sh_flags"] & SH_FLAGS.SHF_STRINGS),
                "entry_size": section["sh_entsize"],
            }
        )
        string_size = None if section is None else section["sh_size"]
        dwarf4_types = elf.get_section_by_name(".debug_types") is not None
    if profile.merge_strings:
        expected_strings = {"merge": True, "strings": True, "entry_size": 1}
    elif path.suffix == ".o" or profile.type_units:
        expected_strings = {"merge": False, "strings": False, "entry_size": 0}
    else:
        expected_strings = None
    if strings != expected_strings or dwarf4_types != (
        profile.version == 4 and profile.type_units
    ):
        raise ValueError(f"{path}: unexpected DWARF sections for {profile.flags}")

    dump = run(["readelf", "--debug-dump=info", path], path.parent).stdout
    signatures = re.findall(r"^\s+Signature:\s+(\S+)", dump, re.MULTILINE)
    dwarf5_types = len(re.findall(r"Unit Type:\s+DW_UT_type\b", dump))
    versions = [
        int(version)
        for version in re.findall(r"^\s+Version:\s+(\d+)", dump, re.MULTILINE)
    ]
    expected_units = (1 if path.suffix == ".o" else 2) + int(profile.type_units)
    if versions != [profile.version] * expected_units:
        raise ValueError(f"{path}: unexpected DWARF versions {versions}")
    if len(signatures) != int(profile.type_units) or dwarf5_types != int(
        profile.version == 5 and profile.type_units
    ):
        raise ValueError(f"{path}: unexpected DWARF unit headers")
    fields = set(_FIELD.findall(dump))
    expected_fields = {
        ("left_sentinel", "4" if swapped else "0"),
        ("right_sentinel", "0" if swapped else "4"),
    }
    if fields != expected_fields:
        raise ValueError(f"{path}: unexpected DWARF member offsets {fields}")

    producers = re.findall(r"DW_AT_producer\s*:[^\n]*?\b(GNU [^\n]+)", dump)
    observed_switches = [
        set(producer.split()) & set((*TYPE_OPTIONS, *STRING_OPTIONS))
        for producer in producers
    ]
    expected_switches = (
        set((*profile.types[-1:], *profile.strings[-1:]))
        if profile.record_switches
        else set()
    )
    if len(producers) != (1 if path.suffix == ".o" else 2) or any(
        switches != expected_switches
        or (f"-gdwarf-{profile.version}" in producer.split()) != profile.record_switches
        for producer, switches in zip(producers, observed_switches, strict=True)
    ):
        raise ValueError(f"{path}: unexpected producer strings {producers}")

    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "producer": producers,
        "string_size": string_size,
        "sections_and_layout": {
            "dwarf_version": versions[0],
            "debug_str": strings,
            "type_storage": ".debug_types"
            if dwarf4_types
            else ".debug_info"
            if dwarf5_types
            else None,
            "type_signatures": signatures,
            "fields": dict(sorted(fields)),
        },
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    objects = {}
    for member in ("left", "right"):
        obj = directory / f"{member}.o"
        compiled = run(
            [
                cc,
                "-std=c++17",
                "-O0",
                "-g",
                f"-fdebug-prefix-map={work}=/abiforge/dwarf",
                *profile.flags,
                "-fPIC",
                *(["-DREORDER_FIELDS"] if swapped else []),
                "-c",
                f"{member}.cpp",
                "-o",
                obj,
            ],
            work,
        )
        if compiled.stdout or compiled.stderr:
            raise ValueError(f"{obj}: unexpected compile diagnostics {compiled}")
        objects[obj] = _inspect(obj, profile, swapped=swapped)
    lib = directory / _LIBRARY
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
        raise ValueError(f"{lib}: unexpected link diagnostics {linked}")
    if dynamic_symbols(lib, "--defined-only").keys() != _EXPORTS:
        raise ValueError(f"{lib}: expected both accessors and no new exports")
    return lib, {
        "objects": {obj.stem: observation for obj, observation in objects.items()},
        "linked": _inspect(lib, profile, swapped=swapped),
    }


def _compare(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, Any]:
    result = CHECKER.judge(old, new)
    return {
        "verdict": result.verdict,
        "findings": sorted(
            (
                finding.kind,
                finding.symbol,
                finding.impact or "",
                tuple(sorted(finding.affected_symbols)),
            )
            for finding in result.findings
        ),
    }


def _projection(observation: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        if key not in {"original", "swapped"}
        else {
            "objects": {
                unit: obj["sections_and_layout"]
                for unit, obj in value["objects"].items()
            },
            "linked": value["linked"]["sections_and_layout"],
        }
        for key, value in observation.items()
        if key != "compiler_settings"
    }


def _check_cover(
    observations: dict[str, Any], cover: dict[Profile, Profile], *, layout_only: bool
) -> None:
    selected = {
        name: _projection(value) if layout_only else value
        for name, value in observations.items()
    }
    for profile, rep in cover.items():
        if profile.name in selected and selected[profile.name] != selected[rep.name]:
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    representatives = {profile.name for profile in cover.values()}
    if len(
        {json.dumps(selected[name], sort_keys=True) for name in representatives}
    ) != len(representatives):
        raise ValueError("two representatives produce identical observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, layout_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "client.cpp").write_text(_CLIENT)
    for member in ("left", "right"):
        (work / f"{member}.cpp").write_text(
            f'#include "packet.hpp"\nextern "C" int read_{member}('
            f"const abi_fixture::MergedDebugPacket* packet) {{\n"
            f"    return packet->{member}_sentinel;\n}}\n"
        )

    plain, _ = _build(work, work / "baseline" / "plain", cc, Profile(4, (), (), ()))
    typed, _ = _build(
        work, work / "baseline" / "typed", cc, Profile(4, (TYPE_OPTIONS[0],), (), ())
    )
    baselines = {
        name: binary_snapshot(path, "old")
        for name, path in {"plain": plain, "typed": typed}.items()
    }
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", plain, "-o", client], work)
    if not _EXPORTS <= dynamic_symbols(client, "--undefined-only").keys():
        raise ValueError("the frozen client must import both accessors")
    controls = {
        name: run_exit_client(client, path.parent, 61)
        for name, path in {"plain": plain, "typed": typed}.items()
    }

    exact = minimum_cover()
    layout = minimum_cover(layout_only=True)
    cover = layout if layout_only else exact
    observations = {}
    for profile in dict.fromkeys(cover.values()) if compact or layout_only else cover:
        compiler_settings = _compiler_settings(work, cc, profile)
        directory = work / "profiles" / profile.name
        original, original_artifacts = _build(work, directory / "original", cc, profile)
        swapped, swapped_artifacts = _build(
            work, directory / "swapped", cc, profile, swapped=True
        )
        if profile.type_units and (
            original_artifacts["linked"]["sections_and_layout"]["type_signatures"]
            == swapped_artifacts["linked"]["sections_and_layout"]["type_signatures"]
        ):
            raise ValueError(
                f"{profile.name}: reordered layout retained its type signature"
            )
        original_snapshot = binary_snapshot(original, "old")
        swapped_snapshot = binary_snapshot(swapped, "new")
        direct = _compare(original_snapshot, swapped_snapshot)
        expected = {
            "verdict": "BREAKING",
            "findings": [
                ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE", ()),
                (
                    "TYPE_FIELD_OFFSET_CHANGED",
                    _PACKET,
                    "BREAKING",
                    tuple(sorted(_EXPORTS)),
                ),
                (
                    "TYPE_FIELD_OFFSET_CHANGED",
                    _PACKET,
                    "BREAKING",
                    tuple(sorted(_EXPORTS)),
                ),
            ],
        }
        if direct != expected:
            raise ValueError(
                f"{profile.name}: changed DWARF-only checker behavior {direct}"
            )
        observations[profile.name] = {
            "compiler_settings": compiler_settings,
            "original": original_artifacts,
            "swapped": swapped_artifacts,
            "client": {
                "original": run_exit_client(client, original.parent, 61),
                "swapped": run_exit_client(client, swapped.parent, 62),
            },
            "checker": {
                "same_profile": direct,
                **{
                    name: {
                        "original": _compare(baseline, original_snapshot),
                        "swapped": _compare(baseline, swapped_snapshot),
                    }
                    for name, baseline in baselines.items()
                },
            },
        }

    if not layout_only:
        _check_cover(observations, exact, layout_only=False)
    _check_cover(observations, layout, layout_only=True)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "layout" if layout_only else "compact" if compact else "reference",
        "controls": controls,
        "rows": {
            profile.name: {
                "flags": profile.flags,
                "observation": observations[profile.name],
                "layout_observation": _projection(observations[profile.name]),
            }
            for profile in cover
            if profile.name in observations
        },
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in exact.items()
            },
            "minimum_replacements": len(set(exact.values())),
            "layout_profile_to_representative": {
                profile.name: rep.name for profile, rep in layout.items()
            },
            "minimum_layout_replacements": len(set(layout.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--layout", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(
            Path(tmp), args.cc, compact=args.compact, layout_only=args.layout
        )
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
