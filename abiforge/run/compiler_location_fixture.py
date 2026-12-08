"""Shared layout witness for GCC DWARF variable and line metadata campaigns."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import CHECKER
from abiforge.run.compiler_option_interactions import binary_snapshot, dynamic_symbols
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

LIBRARY = "liblocation_views_fixture.so"
VIEW_FORMAT_WARNING = (
    "cc1plus: warning: without '-gdwarf-5', '-gvariable-location-views=incompat5' "
    "is equivalent to '-gvariable-location-views'"
)
_RECORD = "LocationPacket"
_FUNCTION = "track_values"
_VARIABLES = {"running", "outcome", "adjusted"}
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


def query_settings(
    work: Path, cc: str, flags: tuple[str, ...], expected: dict[str, str]
) -> dict[str, str]:
    result = run(
        [
            cc,
            "-std=c++17",
            "-g2",
            *flags,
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
    actual = {}
    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in expected:
            actual[fields[0]] = fields[1].strip() if len(fields) == 2 else ""
    if result.stderr or actual != expected:
        raise ValueError(f"{flags}: unexpected GCC option settings {actual}")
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


def read_dies(
    path: Path,
    version: int,
    *,
    swapped: bool,
) -> tuple[str, dict[str, int], dict[str, str | None]]:
    info = run(["readelf", "--debug-dump=info", "-wN", path], path.parent)
    versions = re.findall(r"^\s+Version:\s+(\d+)\s*$", info.stdout, re.MULTILINE)
    if info.stderr or versions != [str(version)]:
        raise ValueError(
            f"{path}: unexpected readelf versions {versions}: {info.stderr}"
        )
    offsets, locations = _die_observations(info.stdout, path)
    expected_offsets = {"left": 4 if swapped else 0, "right": 0 if swapped else 4}
    if offsets != expected_offsets or locations.keys() != _VARIABLES:
        raise ValueError(
            f"{path}: unexpected layout or local-variable DIEs {offsets}, {locations}"
        )
    return info.stdout, offsets, locations


def provider_compile_flags(
    work: Path, flags: tuple[str, ...], *, swapped: bool
) -> list[str]:
    return [
        "-std=c++17",
        "-g2",
        "-gno-record-gcc-switches",
        "-fcf-protection=none",
        f"-fdebug-prefix-map={work}=/abiforge/location-views",
        *flags,
        "-fPIC",
        *(["-DREORDER_FIELDS"] if swapped else []),
    ]


def build_provider(
    work: Path,
    directory: Path,
    cc: str,
    flags: tuple[str, ...],
    expected_diagnostics: list[str],
    *,
    swapped: bool = False,
) -> tuple[Path, Path, list[str]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [
            cc,
            *provider_compile_flags(work, flags, swapped=swapped),
            "-c",
            "provider.cpp",
            "-o",
            obj,
        ],
        work,
    )
    diagnostics = compiled.stderr.splitlines()
    if compiled.stdout or diagnostics != expected_diagnostics:
        raise ValueError(f"{flags}: unexpected compiler diagnostics {compiled}")
    return obj, link_provider(work, obj, cc), diagnostics


def link_provider(work: Path, obj: Path, cc: str) -> Path:
    library = obj.with_name(LIBRARY)
    linked = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{LIBRARY}",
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
    return library


def freeze_client(work: Path, cc: str) -> tuple[Path, int]:
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "provider.cpp").write_text(_PROVIDER)
    (work / "client.cpp").write_text(_CLIENT)
    _, baseline, _ = build_provider(
        work, work / "baseline", cc, ("-O0", "-gdwarf-5"), []
    )
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if _FUNCTION not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client must import the tracking accessor")
    return client, run_exit_client(client, baseline.parent, 147)


def compare_layout(old: Path, new: Path) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    expected = [
        ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
    ]
    if result.verdict != "BREAKING" or findings != expected:
        raise ValueError(
            f"{new}: unexpected checker result {result.verdict}, {findings}"
        )
    return {"verdict": result.verdict, "findings": findings}


def public_controls(
    work: Path,
    comparisons: tuple[tuple[str, Path, Path], ...],
) -> dict[str, Any]:
    out = work / "public-controls"
    observations = {}
    for name, old, new in comparisons:
        result = abicheck_cli.run(
            old,
            new,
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
