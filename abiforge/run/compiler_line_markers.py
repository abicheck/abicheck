"""Check GCC's emitted statement rows, inline entries and view resets."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_line_markers import (
    RESET_OPTIONS,
    STATEMENT_OPTIONS,
    Profile,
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

_RESET_WARNING = (
    "cc1plus: warning: '-ginternal-reset-location-views' is forced disabled "
    "without '-gvariable-location-views'"
)
_INLINE_WARNING = "cc1plus: warning: '-ginline-points' is forced disabled without '-gstatement-frontiers'"
_LINE_ROW = re.compile(
    r"^[ \t]*provider\.cpp[ \t]+(\d+)[ \t]+(0x[\da-f]+|0)"
    r"(?:[ \t]+(\d+))?[ \t]*(x)?[ \t]*$",
    re.MULTILINE,
)
_ZERO_PAIR = re.compile(r"v0+\s+v0+\s+location view pair")


def _inspect(path: Path, profile: Profile, *, swapped: bool) -> dict[str, Any]:
    info, offsets, _ = read_dies(path, profile.version, swapped=swapped)
    decoded = run(
        ["readelf", "--debug-dump=decodedline", "--debug-dump=loc", "-wN", path],
        path.parent,
    )
    if decoded.stderr:
        raise ValueError(f"{path}: unexpected GNU readelf diagnostics {decoded.stderr}")
    source_rows = _LINE_ROW.findall(decoded.stdout)
    statements = sum(bool(statement) for _, _, _, statement in source_rows)
    rows_with_views = sum(bool(view) and int(view) > 0 for _, _, view, _ in source_rows)
    entry_pc = info.count("DW_AT_entry_pc")
    entry_view = info.count("DW_AT_GNU_entry_view")
    pairs = decoded.stdout.count("location view pair")
    zero_pairs = len(_ZERO_PAIR.findall(decoded.stdout))

    policy = profile.artifact_policy
    if profile.optimized:
        expected_statements = 11 if policy.inline else 10 if policy.statements else 12
        expected_entry_pc = int(policy.statements)
        expected_entry_view = int(policy.inline and policy.views)
    else:
        expected_statements = 11 if policy.inline else 10 if policy.statements else 14
        expected_entry_pc = expected_entry_view = int(policy.views)
    expected_zero_pairs = (
        3 if profile.optimized and policy.views and not policy.internal_reset else 0
    )
    expected_pairs = (
        (3 if policy.internal_reset else 6) if profile.optimized and policy.views else 0
    )
    observed = (statements, entry_pc, entry_view, pairs, zero_pairs)
    expected = (
        expected_statements,
        expected_entry_pc,
        expected_entry_view,
        expected_pairs,
        expected_zero_pairs,
    )
    if observed != expected:
        raise ValueError(
            f"{path}: expected line and location evidence {expected}, observed {observed}"
        )
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "field_offsets": offsets,
        "decoded_line_rows": len(source_rows),
        "line_rows_with_views": rows_with_views,
        "statement_rows": statements,
        "inline_entry_pcs": entry_pc,
        "inline_entry_views": entry_view,
        "location_view_pairs": pairs,
        "zero_view_pairs": zero_pairs,
    }


def _build(
    work: Path, directory: Path, cc: str, profile: Profile, *, swapped: bool = False
) -> tuple[Path, dict[str, Any], list[str]]:
    expected_diagnostics = []
    if profile.warns_on_reset:
        expected_diagnostics.append(_RESET_WARNING)
    if profile.warns_on_inline:
        expected_diagnostics.append(_INLINE_WARNING)
    obj, library, diagnostics = build_provider(
        work, directory, cc, profile.flags, expected_diagnostics, swapped=swapped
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
    profiles = work / "profiles"
    default = profiles / Profile("-O2", 5, (), (), (), ()).name
    reset = profiles / Profile("-O2", 5, (), (), (), (RESET_OPTIONS[0],)).name
    no_statements = (
        profiles / Profile("-O2", 5, (), (STATEMENT_OPTIONS[1],), (), ()).name
    )
    return public_controls(
        work,
        (
            (
                "reset_same_layout",
                default / "original" / LIBRARY,
                reset / "original" / LIBRARY,
            ),
            (
                "no_statement_markers_layout_change",
                no_statements / "original" / LIBRARY,
                no_statements / "swapped" / LIBRARY,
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
    reps = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in reps}) != len(reps):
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
