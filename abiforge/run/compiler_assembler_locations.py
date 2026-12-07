"""Verify GCC and GNU assembler ownership of DWARF lines and location views."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_assembler_locations import (
    LOC_OPTIONS,
    LOCVIEW_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_location_views import VIEW_OPTIONS
from abiforge.run.compiler_location_fixture import (
    LIBRARY,
    VIEW_FORMAT_WARNING,
    compare_layout,
    freeze_client,
    link_provider,
    provider_compile_flags,
    public_controls,
    query_settings,
    read_dies,
)
from abiforge.run.compiler_option_interactions import native_gcc
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_LOC = re.compile(r"^[ \t]*\.loc[ \t]+([^\n]+)", re.MULTILINE)
_VIEW_REFERENCE = re.compile(r"[ \t]*\.uleb128[ \t]+(\.LVU\d+)\b")
_COMPILER_ASSEMBLY_PATH = re.compile(
    r"^(?:[^\n]*/)?cc[A-Za-z0-9]+\.s(?=:)", re.MULTILINE
)
_SOURCE_ROW = re.compile(r"^provider\.cpp[ \t]+\d+", re.MULTILINE)


def _inspect_elf(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    info, offsets, _ = read_dies(path, profile.version, swapped=swapped)
    raw_lines = run(["readelf", "--debug-dump=rawline", "-wN", path], path.parent)
    line_versions = re.findall(
        r"^\s*DWARF Version:\s*(\d+)$", raw_lines.stdout, re.MULTILINE
    )
    debug = run(
        ["readelf", "--debug-dump=decodedline", "--debug-dump=loc", "-wN", path],
        path.parent,
    )
    line_rows = len(_SOURCE_ROW.findall(debug.stdout))
    separate = debug.stdout.count("location view pair")
    inline = debug.stdout.count(" views for:")
    pairs = 6 if profile.optimized and profile.views_enabled else 0
    expected = (0, pairs) if profile.inline_views else (pairs, 0)
    if (
        raw_lines.stderr
        or line_versions != [str(profile.version)]
        or debug.stderr
        or not line_rows
        or (separate, inline) != expected
        or info.count("DW_AT_GNU_locviews") != (5 if separate else 0)
    ):
        raise ValueError(
            f"{path}: unexpected line table versions {line_versions}, row count {line_rows}, "
            f"separate/inline views {separate}/{inline}, or readelf diagnostics "
            f"{raw_lines.stderr!r}, {debug.stderr!r}"
        )
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "field_offsets": offsets,
        "line_table_version": int(line_versions[0]),
        "decoded_line_rows": line_rows,
        "separate_view_pairs": separate,
        "inline_view_pairs": inline,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool
) -> tuple[Path | None, dict[str, Any], list[str]]:
    directory.mkdir(parents=True)
    source = directory / "provider.s"
    obj = directory / "provider.o"
    replay_obj = directory / "retained.o"
    command = [cc, *provider_compile_flags(work, profile.flags, swapped=swapped)]
    emitted = run([*command, "-S", "provider.cpp", "-o", source], work)
    warnings = emitted.stderr.splitlines()
    if emitted.stdout or warnings != (
        [VIEW_FORMAT_WARNING] if profile.warns_on_format else []
    ):
        raise ValueError(
            f"{profile.name}: unexpected GCC emission diagnostics: {emitted.stderr}"
        )
    assembly = source.read_bytes()
    listing = assembly.decode()
    directives = _LOC.findall(listing)
    directive_views = sum("view" in directive.split() for directive in directives)
    references = [
        (number, match[1])
        for number, line in enumerate(listing.splitlines(), 1)
        if (match := _VIEW_REFERENCE.match(line))
    ]
    expected_directives = (
        ((22 if profile.views_enabled else 19) if profile.optimized else 14)
        if profile.assembler_writes_lines
        else 0
    )
    if (
        len(directives) != expected_directives
        or directive_views != (expected_directives if profile.views_enabled else 0)
        or len(references) != (11 if profile.assembler_view_references else 0)
    ):
        raise ValueError(
            f"{profile.name}: unexpected .loc or .LVU emission in {source}"
        )

    # Exercise both GCC's normal source-to-object command and the assembler
    # independently, feeding it the retained GCC output.
    compiled = run([*command, "-c", "provider.cpp", "-o", obj], work, check=False)
    assembled = run(
        [*command, "-x", "assembler", "-c", source, "-o", replay_obj], work, check=False
    )
    replay_diagnostics = assembled.stderr.replace(
        f"{source}:", "<assembly>:"
    ).splitlines()
    direct_diagnostics = _COMPILER_ASSEMBLY_PATH.sub(
        "<assembly>", compiled.stderr
    ).splitlines()
    expected_exit = int(profile.assembler_rejects)
    expected_assembler_diagnostics = (
        [
            "<assembly>: Assembler messages:",
            *(
                f"<assembly>:{number}: Error: leb128 operand is an undefined symbol: {symbol}"
                for number, symbol in references
            ),
        ]
        if profile.assembler_rejects
        else []
    )
    if (
        compiled.returncode != expected_exit
        or assembled.returncode != expected_exit
        or compiled.stdout
        or assembled.stdout
        or replay_diagnostics != expected_assembler_diagnostics
        or direct_diagnostics != warnings + replay_diagnostics
    ):
        raise ValueError(
            f"{profile.name}: unexpected source or assembly result: {compiled.stderr!r}, {assembled.stderr!r}"
        )
    evidence = {
        "assembly_sha256": hashlib.sha256(assembly).hexdigest(),
        "loc_directives": len(directives),
        "loc_view_directives": directive_views,
        "symbolic_view_operands": len(references),
        "assembler_exit": assembled.returncode,
        "assembler_diagnostics": replay_diagnostics,
        "object": None,
        "linked": None,
    }
    if profile.assembler_rejects:
        if obj.exists() or replay_obj.exists():
            raise ValueError(
                f"{profile.name}: the rejected assembly produced an object"
            )
        return None, evidence, warnings

    if obj.read_bytes() != replay_obj.read_bytes():
        raise ValueError(
            f"{profile.name}: retaining the GCC assembly changed the object"
        )
    library = link_provider(work, obj, cc)
    evidence["object"] = _inspect_elf(obj, profile, swapped=swapped)
    evidence["linked"] = _inspect_elf(library, profile, swapped=swapped)
    return library, evidence, warnings


def _observe(work: Path, client: Path, cc: str, profile: Profile) -> dict[str, Any]:
    settings = query_settings(
        work,
        cc,
        profile.flags,
        {"-gdwarf-": str(profile.version), **profile.compiler_settings},
    )
    directory = work / "profiles" / profile.name
    old, before, before_warnings = _build(
        work, directory / "original", cc, profile, swapped=False
    )
    new, after, after_warnings = _build(
        work, directory / "swapped", cc, profile, swapped=True
    )
    outcomes = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        outcomes["client"] = {
            "original": run_exit_client(client, old.parent, 147),
            "swapped": run_exit_client(client, new.parent, 144),
        }
        outcomes["checker"] = compare_layout(old, new)
    return {
        "flags": profile.flags,
        "observation": {
            "compiler_settings": settings,
            "compiler_diagnostics": {
                "original": before_warnings,
                "swapped": after_warnings,
            },
            **outcomes,
        },
        "artifact_observation": outcomes,
    }


def _check_cover(rows: dict[str, Any], cover: dict[Profile, Profile], key: str) -> None:
    for profile, rep in cover.items():
        if profile.name in rows and rows[profile.name][key] != rows[rep.name][key]:
            raise ValueError(f"{profile.name}: observations differ from {rep.name}")
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def _public_checks(work: Path, schedule: dict[Profile, Profile]) -> dict[str, Any]:
    delegated = schedule[Profile("-O2", 5, (), (), ())]
    generated = schedule[
        Profile("-O2", 5, (LOC_OPTIONS[1],), (LOCVIEW_OPTIONS[1],), (VIEW_OPTIONS[0],))
    ]
    profiles = work / "profiles"
    gcc_provider = profiles / generated.name
    return public_controls(
        work,
        (
            (
                "line_table_owner_same_layout",
                profiles / delegated.name / "original" / LIBRARY,
                gcc_provider / "original" / LIBRARY,
            ),
            (
                "compiler_generated_lines_layout_change",
                gcc_provider / "original" / LIBRARY,
                gcc_provider / "swapped" / LIBRARY,
            ),
        ),
    )


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, control = freeze_client(work, cc)
    assembler = run([cc, "-print-prog-name=as"], work).stdout.strip()
    assembler_version = run([assembler, "--version"], work).stdout.splitlines()[0]
    joint_cover = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    selected = artifact_cover if artifacts_only else joint_cover
    profiles = (
        dict.fromkeys(selected.values()) if compact or artifacts_only else selected
    )
    rows = {profile.name: _observe(work, client, cc, profile) for profile in profiles}
    if not artifacts_only:
        _check_cover(rows, joint_cover, "observation")
    _check_cover(rows, artifact_cover, "artifact_observation")
    return {
        "compiler": compiler,
        "assembler": assembler_version,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "original_client": control,
            "public_comparisons": _public_checks(work, artifact_cover),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {
                p.name: r.name for p, r in joint_cover.items()
            },
            "minimum_replacements": len(set(joint_cover.values())),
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
