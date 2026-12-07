"""Verify GNU location tracking and views through exact ELF and a frozen client."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from abiforge.model.compiler_location_views import (
    VIEW_OPTIONS,
    Profile,
    ViewMode,
    minimum_cover,
)
from abiforge.run.compiler_location_fixture import (
    LIBRARY,
    build_provider,
    compare_layout,
    freeze_client,
    public_controls,
    query_settings,
    read_dies,
)
from abiforge.run.compiler_option_interactions import native_gcc
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_WARNING = (
    "cc1plus: warning: without '-gdwarf-5', '-gvariable-location-views=incompat5' "
    "is equivalent to '-gvariable-location-views'"
)


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {
            section.name: section["sh_size"]
            for section in elf.iter_sections()
            if section.name.startswith(".debug_")
        }
    info, offsets, variables = read_dies(path, profile.version, swapped=swapped)
    loc = run(["readelf", "--debug-dump=loc", "-wN", path], path.parent)
    if loc.stderr:
        raise ValueError(f"{path}: unexpected GNU readelf diagnostics {loc.stderr}")
    location_section = ".debug_loc" if profile.version == 4 else ".debug_loclists"
    tracking = profile.tracking_state[0] is True
    encoded_sections = sections.keys() & {".debug_loc", ".debug_loclists"}
    if encoded_sections != ({location_section} if tracking else set()):
        raise ValueError(
            f"{path}: unexpected sections for variable tracking {encoded_sections}"
        )
    separate = loc.stdout.count("location view pair")
    inline = loc.stdout.count(" views for:")
    locview_attributes = info.count("DW_AT_GNU_locviews")
    entry_views = info.count("DW_AT_GNU_entry_view")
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
    obj, library, diagnostics = build_provider(
        work,
        directory,
        cc,
        profile.flags,
        [_WARNING] if profile.warns_on_views else [],
        swapped=swapped,
    )
    return (
        library,
        {
            "object": _inspect(obj, profile, swapped=swapped),
            "linked": _inspect(library, profile, swapped=swapped),
        },
        diagnostics,
    )


def _public_controls(work: Path) -> dict[str, Any]:
    separate = work / "profiles" / Profile("-O2", 5, (), (), ()).name
    inline = work / "profiles" / Profile("-O2", 5, (), (), (VIEW_OPTIONS[2],)).name
    return public_controls(
        work,
        (
            (
                "view_format_same_layout",
                separate / "original" / LIBRARY,
                inline / "original" / LIBRARY,
            ),
            (
                "inline_views_layout_change",
                inline / "original" / LIBRARY,
                inline / "swapped" / LIBRARY,
            ),
        ),
    )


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
    client, control = freeze_client(work, cc)
    joint = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    rows = {}
    for profile in (
        dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    ):
        settings = query_settings(
            work,
            cc,
            profile.flags,
            {"-gdwarf-": str(profile.version), **profile.compiler_settings},
        )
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
            "checker": compare_layout(old, new),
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
