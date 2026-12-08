"""Measure GCC debugger options and legacy selectors with a frozen ABI client."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_debug_controls import (
    COLUMN,
    TOGGLE,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_debug_levels import (
    LIBRARY,
    compare_debug_layout,
    compile_provider,
    freeze_client,
    inspect_debug_elf,
    link_provider,
    prepare_fixture,
    provider_command,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_option_interactions import native_gcc
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

_FRONTEND = re.compile(r'^[ \t]+"?[^"\n ]*/cc1plus"?(?:\s|$)', re.MULTILINE)


def _query(work: Path, cc: str, profile: Profile) -> dict[str, str]:
    result = run(
        [
            *provider_command(work, cc, profile.flags),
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
    expected = {
        "-ggdb": "",
        "-gdwarf-": str(profile.settings.version),
        COLUMN[0]: "[enabled]" if profile.columns else "[disabled]",
        TOGGLE[0]: "[disabled]",
    }
    settings = {
        fields[0]: " ".join(fields[1:])
        for line in result.stdout.splitlines()
        if (fields := line.split()) and fields[0] in expected
    }
    if result.stderr or settings != expected:
        raise ValueError(
            f"{profile.name}: unexpected GCC settings {settings}, {result.stderr}"
        )
    return settings


def _retired_warnings(cc: str, profile: Profile) -> list[str]:
    return [
        f"{Path(cc).name}: warning: switch '{flag}' is no longer supported"
        for flag in profile.retired
    ]


def _trace_legacy(work: Path, cc: str, profile: Profile) -> bool:
    trace = run(
        [
            *provider_command(work, cc, profile.flags),
            "-###",
            "-c",
            "provider.cpp",
            "-o",
            "/dev/null",
        ],
        work,
        check=False,
    )
    driver_rejects = bool(profile.rejection and profile.rejection[0] == "driver")
    frontend = bool(_FRONTEND.search(trace.stderr))
    warnings = [line for line in trace.stderr.splitlines() if ": warning:" in line]
    if (
        trace.stdout
        or trace.returncode != int(driver_rejects)
        or frontend == driver_rejects
        or warnings != _retired_warnings(cc, profile)
    ):
        raise ValueError(f"{profile.name}: unexpected GCC driver route: {trace.stderr}")
    return frontend


def _build(
    work: Path,
    cc: str,
    directory: Path,
    profile: Profile,
    *,
    legacy: bool,
    swapped: bool,
) -> tuple[Path | None, dict[str, Any], list[str]]:
    obj, compiled = compile_provider(
        work, directory, cc, profile.flags, swapped=swapped, check=False
    )
    diagnostics = compiled.stderr.splitlines()
    warnings = _retired_warnings(cc, profile)
    if rejection := profile.rejection:
        phase, message = rejection
        program = Path(cc).name if phase == "driver" else "cc1plus"
        error = f"{program}: error: {message}"
        if (
            compiled.returncode != 1
            or compiled.stdout
            or diagnostics != [*warnings, error]
            or obj.exists()
        ):
            raise ValueError(
                f"{profile.name}: unexpected compiler rejection: {compiled.stderr}"
            )
        return (
            None,
            {
                "exit": compiled.returncode,
                "object": None,
                "linked": None,
                "rejection": {"phase": phase, "diagnostic": diagnostics[-1]},
            },
            diagnostics[:-1],
        )
    if compiled.returncode or compiled.stdout or diagnostics != warnings:
        raise ValueError(
            f"{profile.name}: unexpected compile diagnostics: {compiled.stderr}"
        )
    library = link_provider(work, cc, obj)
    columns = None if legacy else profile.columns
    return (
        library,
        {
            "exit": compiled.returncode,
            "object": inspect_debug_elf(
                obj, profile.settings, swapped=swapped, columns=columns
            ),
            "linked": inspect_debug_elf(
                library, profile.settings, swapped=swapped, columns=columns
            ),
        },
        diagnostics,
    )


def _observe(
    work: Path, cc: str, profile: Profile, client: Path, *, legacy: bool
) -> dict[str, Any]:
    if legacy:
        compiler: dict[str, Any] = {
            "frontend_selected": _trace_legacy(work, cc, profile)
        }
    else:
        compiler = {"compiler_settings": _query(work, cc, profile)}
    directory = work / "profiles" / profile.name
    old, before, before_warnings = _build(
        work, cc, directory / "original", profile, legacy=legacy, swapped=False
    )
    new, after, after_warnings = _build(
        work, cc, directory / "swapped", profile, legacy=legacy, swapped=True
    )
    artifacts: dict[str, Any] = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        artifacts["client"] = {
            "original": run_exit_client(client, old.parent, 27),
            "swapped": run_exit_client(client, new.parent, 72),
        }
        artifacts["checker"] = compare_debug_layout(old, new, profile.settings)
    return {
        "flags": profile.flags,
        "observation": {
            **compiler,
            "warnings": {"original": before_warnings, "swapped": after_warnings},
            **artifacts,
        },
        "artifact_observation": artifacts,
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


def _public_checks(
    work: Path, cover: dict[Profile, Profile], *, legacy: bool
) -> dict[str, Any]:
    profiles = work / "profiles"

    def library(flags: tuple[str, ...], side: str) -> Path:
        return profiles / cover[Profile(flags)].name / side / LIBRARY

    comparisons: tuple[tuple[str, Path, Path], ...]
    if legacy:
        comparisons = (
            (
                "retired_with_dwarf",
                library(("-gcoff", "-gdwarf-4"), "original"),
                library(("-gcoff", "-gdwarf-4"), "swapped"),
            ),
            (
                "retired_without_dwarf",
                library(("-gstabs",), "original"),
                library(("-gstabs",), "swapped"),
            ),
        )
    else:
        comparisons = (
            (
                "toggle_enables_layout",
                library(("-gtoggle",), "original"),
                library(("-gtoggle",), "swapped"),
            ),
            (
                "toggle_removes_layout",
                library(("-ggdb", "-gtoggle"), "original"),
                library(("-ggdb", "-gtoggle"), "swapped"),
            ),
            (
                "columns_same_layout",
                library(("-ggdb",), "original"),
                library(("-ggdb", "-gno-column-info"), "original"),
            ),
        )
    return public_controls(work, comparisons)


def _invalid_level(work: Path, cc: str) -> dict[str, Any]:
    obj, result = compile_provider(
        work, work / "invalid-level", cc, ("-ggdb4",), check=False
    )
    diagnostic = f"{Path(cc).name}: error: debug output level '4' is too high"
    if (
        result.returncode != 1
        or result.stdout
        or result.stderr.splitlines() != [diagnostic]
        or obj.exists()
    ):
        raise ValueError(f"-ggdb4: unexpected compiler result {result}")
    return {"exit": result.returncode, "diagnostic": diagnostic}


def replay(
    work: Path,
    cc: str = "g++",
    *,
    compact: bool = False,
    artifacts_only: bool = False,
    legacy: bool = False,
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    client, value = freeze_client(work, cc, 5)
    joint = minimum_cover(legacy=legacy)
    artifacts = minimum_cover(legacy=legacy, artifacts_only=True)
    cover = artifacts if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(work, cc, profile, client, legacy=legacy)
        for profile in profiles
    }
    if not artifacts_only:
        _check_cover(rows, joint, "observation")
    _check_cover(rows, artifacts, "artifact_observation")
    controls = {
        "original_client": value,
        "public_comparisons": _public_checks(work, artifacts, legacy=legacy),
    }
    if not legacy:
        controls["invalid_gdb_level"] = _invalid_level(work, cc)
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": controls,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifacts.items()
            },
            "minimum_artifact_replacements": len(set(artifacts.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--legacy", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp),
            args.cc,
            compact=args.compact,
            artifacts_only=args.artifacts,
            legacy=args.legacy,
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
