"""Verify GNU location tracking and views through exact ELF and a frozen client."""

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
from abiforge.model.compiler_location_views import (
    VIEW_OPTIONS,
    Profile,
    ViewMode,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LIBRARY = "liblocation_views_fixture.so"
_RECORD = "LocationPacket"
_FUNCTION = "track_values"
_VARIABLES = {"running", "outcome", "adjusted"}
_WARNING = (
    "cc1plus: warning: without '-gdwarf-5', '-gvariable-location-views=incompat5' "
    "is equivalent to '-gvariable-location-views'"
)
_HEADER = """\
struct LocationPacket {
#ifdef REORDER_FIELDS
    int right;
    int left;
#else
    int left;
    int right;
#endif
};
extern "C" int track_values(const LocationPacket*);
"""
_PROVIDER = """\
#include "packet.hpp"
static inline __attribute__((always_inline)) int bump(int value) {
    int adjusted = value + 13;
    asm volatile("" : "+r"(adjusted));
    return adjusted * 3;
}
extern "C" int track_values(const LocationPacket* packet) {
    const int input = packet->left;
    int running = input + 17;
    int outcome = bump(running);
    running += outcome;
    asm volatile("" : "+r"(running));
    return running - input + 4 * packet->right;
}
"""
_CLIENT = """\
#include "packet.hpp"
int main() {
    const LocationPacket value{4, 7};
    return track_values(&value);
}
"""
_DIE = re.compile(
    r"^[ \t]*<(\d+)><[\da-f]+>:[^\n]*\((DW_TAG_\w+)\)\n(.*?)(?=^[ \t]*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)
_NAME = re.compile(r"DW_AT_name[ \t]*:[^\n]*?([^:\n]+)$", re.MULTILINE)
_OFFSET = re.compile(
    r"DW_AT_data_member_location[ \t]*:[ \t]*(\d+)[ \t]*$", re.MULTILINE
)
_LOCATION = re.compile(r"DW_AT_location[ \t]*:[ \t]*([^\n]+)")


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            cc,
            "-std=c++17",
            "-g2",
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
    expected = {"-gdwarf-": str(profile.version), **profile.compiler_settings}
    actual = {}
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in expected:
            actual[fields[0]] = fields[1].strip() if len(fields) == 2 else ""
    if result.stderr or actual != expected:
        raise ValueError(f"{profile.name}: unexpected GCC option settings {actual}")
    return actual


def _die_observations(
    info: str, path: Path
) -> tuple[dict[str, int], dict[str, str | None]]:
    offsets = {}
    locations = {}
    record_depth = -1
    for depth_text, tag, attrs in _DIE.findall(info):
        depth = int(depth_text)
        if depth <= record_depth:
            record_depth = -1
        match = _NAME.search(attrs)
        name = match[1].strip() if match else ""
        if tag == "DW_TAG_structure_type" and name == _RECORD:
            record_depth = depth
        elif (
            tag == "DW_TAG_member"
            and record_depth >= 0
            and depth == record_depth + 1
            and name in {"left", "right"}
        ):
            location = _OFFSET.search(attrs)
            if location is None:
                raise ValueError(f"{path}: field {name} lacks its offset")
            offsets[name] = int(location[1])
        elif tag == "DW_TAG_variable" and name in _VARIABLES:
            location = _LOCATION.search(attrs)
            locations[name] = location[1].strip() if location else None
    return offsets, locations


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {
            section.name: section["sh_size"]
            for section in elf.iter_sections()
            if section.name.startswith(".debug_")
        }
    info = run(["readelf", "--debug-dump=info", "-wN", path], path.parent)
    loc = run(["readelf", "--debug-dump=loc", "-wN", path], path.parent)
    versions = re.findall(r"^\s+Version:\s+(\d+)\s*$", info.stdout, re.MULTILINE)
    if info.stderr or loc.stderr or versions != [str(profile.version)]:
        raise ValueError(
            f"{path}: unexpected GNU readelf diagnostics {info.stderr}{loc.stderr}"
        )
    offsets, variables = _die_observations(info.stdout, path)
    expected_offsets = {"left": 4 if swapped else 0, "right": 0 if swapped else 4}
    if offsets != expected_offsets or variables.keys() != _VARIABLES:
        raise ValueError(
            f"{path}: unexpected layout or local-variable DIEs {offsets}, {variables}"
        )
    location_section = ".debug_loc" if profile.version == 4 else ".debug_loclists"
    tracking = profile.tracking_state[0] is True
    encoded_sections = sections.keys() & {".debug_loc", ".debug_loclists"}
    if encoded_sections != ({location_section} if tracking else set()):
        raise ValueError(
            f"{path}: unexpected sections for variable tracking {encoded_sections}"
        )
    separate = loc.stdout.count("location view pair")
    inline = loc.stdout.count(" views for:")
    locview_attributes = info.stdout.count("DW_AT_GNU_locviews")
    entry_views = info.stdout.count("DW_AT_GNU_entry_view")
    location_ops = loc.stdout.count("DW_OP_")
    mode = profile.artifact_view
    if (
        bool(location_ops) != tracking
        or bool(separate) != (mode == ViewMode.SEPARATE)
        or bool(inline) != (mode == ViewMode.INLINE)
        or bool(locview_attributes) != (mode == ViewMode.SEPARATE)
        or (mode == ViewMode.ENTRY_ONLY and not entry_views)
    ):
        raise ValueError(
            f"{path}: unexpected location evidence {location_ops}, {separate}, {inline}, "
            f"{locview_attributes}, {entry_views}, expected {mode}"
        )
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "debug_sections": sections,
        "dwarf_version": profile.version,
        "field_offsets": offsets,
        "variable_locations": variables,
        "location_ops": location_ops,
        "separate_view_pairs": separate,
        "inline_view_pairs": inline,
        "locview_attributes": locview_attributes,
        "entry_view_attributes": entry_views,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any], list[str]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [
            cc,
            "-std=c++17",
            "-g2",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/location-views",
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
    diagnostics = compiled.stderr.splitlines()
    if compiled.stdout or diagnostics != ([_WARNING] if profile.warns_on_views else []):
        raise ValueError(f"{profile.name}: unexpected compiler diagnostics {compiled}")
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
        raise ValueError(f"{library}: unexpected link diagnostics or exported symbols")
    return (
        library,
        {
            "object": _inspect(obj, profile, swapped=swapped),
            "linked": _inspect(library, profile, swapped=swapped),
        },
        diagnostics,
    )


def _compare(old: Path, new: Path, profile: Profile) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    expected = [
        ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
    ]
    if result.verdict != "BREAKING" or findings != expected:
        raise ValueError(
            f"{profile.name}: unexpected checker result {result.verdict}, {findings}"
        )
    return {"verdict": result.verdict, "findings": findings}


def _public_controls(work: Path) -> dict[str, Any]:
    def library(profile: Profile, side: str) -> Path:
        return work / "profiles" / profile.name / side / _LIBRARY

    separate = Profile("-O2", 5, (), (), ())
    inline = Profile("-O2", 5, (), (), (VIEW_OPTIONS[2],))
    comparisons = (
        ("view_format_same_layout", separate, inline, "original"),
        ("inline_views_layout_change", inline, inline, "swapped"),
    )
    out = work / "public-controls"
    observations = {}
    for name, old_profile, new_profile, side in comparisons:
        result = abicheck_cli.run(
            library(old_profile, "original"),
            library(new_profile, side),
            out,
            headers=None,
            stem=name,
            timeout=60,
        )
        if not result.reports:
            raise ValueError(f"{name}: public workflow produced no report")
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
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "provider.cpp").write_text(_PROVIDER)
    (work / "client.cpp").write_text(_CLIENT)
    baseline, _, _ = _build(work, work / "baseline", cc, Profile("-O0", 5, (), (), ()))
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if _FUNCTION not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client must import the tracking accessor")
    control = run_exit_client(client, baseline.parent, 147)
    joint = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        settings = _query(work, cc, profile)
        directory = work / "profiles" / profile.name
        old, before, old_warnings = _build(work, directory / "original", cc, profile)
        new, after, new_warnings = _build(
            work, directory / "swapped", cc, profile, swapped=True
        )
        observation = {
            "original": before,
            "swapped": after,
            "client": {
                "original": run_exit_client(client, old.parent, 147),
                "swapped": run_exit_client(client, new.parent, 144),
            },
            "checker": _compare(old, new, profile),
        }
        rows[profile.name] = {
            "flags": profile.flags,
            "observation": {
                "compiler_settings": settings,
                "compiler_diagnostics": {
                    "original": old_warnings,
                    "swapped": new_warnings,
                },
                **observation,
            },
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
            "original_client": control,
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
