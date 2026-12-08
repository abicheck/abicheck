"""Check GCC debug levels, DWARF versions and widths against a frozen client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.checkers import abicheck_cli
from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_debug_levels import DebugSettings, Profile, minimum_cover
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

LIBRARY = "libdebug_level_fixture.so"
_RECORD = "DebugLevelPacket"
_SYMBOL = "read_debug_packet"
_HEADER = """\
#define DEBUG_LEVEL_WITNESS_VALUE 37
struct DebugLevelPacket {
#ifdef REORDER_FIELDS
    int right_sentinel;
    int left_sentinel;
#else
    int left_sentinel;
    int right_sentinel;
#endif
};
extern "C" int read_debug_packet(const DebugLevelPacket*);
"""
_PROVIDER = """\
#include "packet.hpp"
extern "C" int read_debug_packet(const DebugLevelPacket* packet) {
    return packet->left_sentinel * 10 + packet->right_sentinel;
}
"""
_CLIENT = """\
#include "packet.hpp"
int main() {
    const DebugLevelPacket packet{2, 7};
    return read_debug_packet(&packet);
}
"""
_MEMBER = re.compile(
    r"\(DW_TAG_member\)\n(.*?)(?=^\s*<\d+><|\Z)",
    re.MULTILINE | re.DOTALL,
)


def _query(work: Path, cc: str, flags: tuple[str, ...]) -> dict[str, int]:
    result = run(
        [
            cc,
            "-std=c++17",
            "-O0",
            "-gno-record-gcc-switches",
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
    expected = {"-gdwarf-", "-gdwarf32", "-gdwarf64"}
    values = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in expected:
            values[fields[0]] = fields[1]
    widths = {
        width for width in (32, 64) if values.get(f"-gdwarf{width}") == "[enabled]"
    }
    if result.stderr or values.keys() != expected or len(widths) != 1:
        raise ValueError(f"{flags}: unexpected GCC version or width settings {values}")
    return {"version": int(values["-gdwarf-"]), "width": widths.pop()}


def _fields(dump: str) -> dict[str, int]:
    fields = {}
    for block in _MEMBER.findall(dump):
        name = re.search(
            r"DW_AT_name\s*:[^\n]*\b(left_sentinel|right_sentinel)\s*\n", block
        )
        # DWARF 2 and 3 encode these same constant offsets as expressions.
        offset = re.search(
            r"DW_AT_data_member_location\s*:\s*(?:(\d+)\s*$|[^\n]*DW_OP_plus_uconst:\s*(\d+)\))",
            block,
            re.MULTILINE,
        )
        if name is None or offset is None:
            raise ValueError(f"unexpected GNU readelf member record {block}")
        fields[name[1]] = int(offset[1] or offset[2])
    return fields


def inspect_debug_elf(
    path: Path, settings: DebugSettings, *, swapped: bool, columns: bool | None = None
) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {
            section.name: section["sh_size"]
            for section in elf.iter_sections()
            if section.name.startswith(".debug_")
        }
    info = run(["readelf", "--debug-dump=info", path], path.parent)
    if info.stderr:
        raise ValueError(f"{path}: unexpected debug info diagnostics {info.stderr}")
    versions = re.findall(r"^\s+Version:\s+(\d+)\s*$", info.stdout, re.MULTILINE)
    widths = re.findall(r"^\s+Length:[^\n]+\((32|64)-bit\)", info.stdout, re.MULTILINE)
    if settings.level:
        if (
            versions != [str(settings.version)]
            or widths != [str(settings.width)]
            or not ({".debug_info", ".debug_line"} <= sections.keys())
        ):
            raise ValueError(
                f"{path}: missing requested DWARF version, width or line data"
            )
    elif sections or versions or widths:
        raise ValueError(f"{path}: level zero produced debug information")
    expected_fields = (
        {"left_sentinel": 4 if swapped else 0, "right_sentinel": 0 if swapped else 4}
        if settings.level >= 2
        else {}
    )
    offsets = _fields(info.stdout)
    if offsets != expected_fields or (f": {_RECORD}" in info.stdout) != (
        settings.level >= 2
    ):
        raise ValueError(f"{path}: unexpected field offsets {offsets}")
    macro_marker = None
    if ".debug_macro" in sections:
        macros = run(["readelf", "--debug-dump=macro", path], path.parent)
        values = set(
            re.findall(
                r"macro\s*:\s*DEBUG_LEVEL_WITNESS_VALUE\s+(\d+)\s*$",
                macros.stdout,
                re.MULTILINE,
            )
        )
        if macros.stderr or values != {"37"}:
            raise ValueError(
                f"{path}: unexpected macro observations {values}, {macros.stderr}"
            )
        macro_marker = 37
    if (macro_marker is not None) != (settings.level == 3):
        raise ValueError(
            f"{path}: macro information disagrees with debug level {settings.level}"
        )
    observation = {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "debug_sections": sections,
        "dwarf_version": int(versions[0]) if versions else None,
        "dwarf_width": int(widths[0]) if widths else None,
        "field_offsets": offsets,
        "macro_marker": macro_marker,
    }
    if columns is not None:
        line = run(["readelf", "--debug-dump=rawline", path], path.parent)
        declarations = info.stdout.count("DW_AT_decl_column")
        statements = line.stdout.count("Set column")
        expected = (
            (1 if settings.level == 1 else 5, 5)
            if columns and settings.level
            else (0, 0)
        )
        if line.stderr or (declarations, statements) != expected:
            raise ValueError(
                f"{path}: unexpected DWARF columns {declarations}, {statements}"
            )
        observation["declaration_columns"] = declarations
        observation["line_column_changes"] = statements
    return observation


def provider_command(
    work: Path, cc: str, flags: tuple[str, ...], *, swapped: bool = False
) -> list[str]:
    return [
        cc,
        "-std=c++17",
        "-O0",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/debug-levels",
        *flags,
        "-fPIC",
        *(["-DREORDER_FIELDS"] if swapped else []),
    ]


def compile_provider(
    work: Path,
    directory: Path,
    cc: str,
    flags: tuple[str, ...],
    *,
    swapped: bool = False,
    check: bool = True,
) -> tuple[Path, subprocess.CompletedProcess[str]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    compiled = run(
        [
            *provider_command(work, cc, flags, swapped=swapped),
            "-c",
            "provider.cpp",
            "-o",
            obj,
        ],
        work,
        check=check,
    )
    return obj, compiled


def link_provider(work: Path, cc: str, obj: Path) -> Path:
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
        or dynamic_symbols(library, "--defined-only").keys() != {_SYMBOL}
    ):
        raise ValueError(f"{library}: unexpected link diagnostics or exports {linked}")
    return library


def _build(
    work: Path,
    directory: Path,
    cc: str,
    flags: tuple[str, ...],
    settings: DebugSettings,
    *,
    swapped: bool = False,
) -> tuple[Path, dict[str, Any]]:
    obj, compiled = compile_provider(work, directory, cc, flags, swapped=swapped)
    if compiled.stdout or compiled.stderr:
        raise ValueError(f"{obj}: unexpected compile diagnostics {compiled}")
    library = link_provider(work, cc, obj)
    return library, {
        "object": inspect_debug_elf(obj, settings, swapped=swapped),
        "linked": inspect_debug_elf(library, settings, swapped=swapped),
    }


def compare_debug_layout(
    old: Path, new: Path, settings: DebugSettings
) -> dict[str, Any]:
    result = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in result.findings)
    expected = (
        (
            "BREAKING",
            [
                ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
                ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
                ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
            ],
        )
        if settings.level >= 2
        else ("NO_CHANGE", [])
    )
    if (result.verdict, findings) != expected:
        raise ValueError(f"{new}: unexpected checker outcome {result}")
    return {"verdict": result.verdict, "findings": findings}


def _public_controls(work: Path) -> dict[str, Any]:
    def library(profile: Profile, side: str) -> Path:
        return work / "profiles" / profile.name / side / LIBRARY

    no_debug = Profile((), ())
    limited = Profile(("-g1",), ())
    normal = Profile(("-g",), ())
    comparisons = (
        ("no_debug", no_debug, no_debug, "swapped"),
        ("limited_debug", limited, limited, "swapped"),
        ("normal_debug", normal, normal, "swapped"),
        ("reduced_debug_same_layout", normal, limited, "original"),
    )
    out = work / "public-controls"
    out.mkdir()
    observations = {}
    for name, left, right, side in comparisons:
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
            "evidence_tier": report["evidence_tier"],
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


def prepare_fixture(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.hpp").write_text(_HEADER)
    (work / "provider.cpp").write_text(_PROVIDER)
    (work / "client.cpp").write_text(_CLIENT)


def freeze_client(work: Path, cc: str, default_version: int) -> tuple[Path, int]:
    baseline, _ = _build(
        work,
        work / "baseline",
        cc,
        ("-g2",),
        DebugSettings(default_version, 2, 32),
    )
    client = work / "client"
    run([cc, "-std=c++17", "-O0", "client.cpp", baseline, "-o", client], work)
    if _SYMBOL not in dynamic_symbols(client, "--undefined-only"):
        raise ValueError("the frozen client must import the packet accessor")
    return client, run_exit_client(client, baseline.parent, 27)


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    defaults = _query(work, cc, ())
    default_version = defaults["version"]
    if default_version not in range(2, 6) or defaults["width"] != 32:
        raise ValueError(f"unsupported default GCC DWARF settings {defaults}")
    client, control = freeze_client(work, cc, default_version)
    joint = minimum_cover(default_version)
    artifact_cover = minimum_cover(default_version, artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        settings = profile.settings(default_version)
        compiler_settings = _query(work, cc, profile.flags)
        if compiler_settings != {"version": settings.version, "width": settings.width}:
            raise ValueError(
                f"{profile.name}: GCC settings disagree with the model: {compiler_settings}"
            )
        directory = work / "profiles" / profile.name
        old, before = _build(work, directory / "original", cc, profile.flags, settings)
        new, after = _build(
            work, directory / "swapped", cc, profile.flags, settings, swapped=True
        )
        observation = {
            "original": before,
            "swapped": after,
            "client": {
                "original": run_exit_client(client, old.parent, 27),
                "swapped": run_exit_client(client, new.parent, 72),
            },
            "checker": compare_debug_layout(old, new, settings),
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
            "default_settings": defaults,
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
