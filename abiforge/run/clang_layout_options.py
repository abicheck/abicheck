"""Certify compact Clang packing and width schedules on Linux x86-64."""

from __future__ import annotations

import argparse
import json
import platform
import tempfile
from dataclasses import asdict
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.model.clang_layout_options import (
    PROFILES,
    Profile,
    artifact_schedule,
    diagnostic_schedule,
)
from abiforge.model.compiler_enum_widths import ENUM, WCHAR
from abiforge.model.compiler_inventory import OptionInventory, option_inventory
from abiforge.model.compiler_packing import PACK
from abiforge.run.clang_layout_fixture import (
    compile_provider,
    fingerprint,
    freeze_client,
    link_provider,
    observe_calls,
    observe_client,
    observe_dwarf,
    write_sources,
)
from abiforge.run.compiler_observation_schedules import measure_schedule

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_ADVERTISED = {f"{PACK}=<value>", ENUM, WCHAR, "-fno-short-wchar"}


def _toolchain(cc: str) -> tuple[str, OptionInventory]:
    driver = which(cc)
    if (
        (platform.system(), platform.machine()) != ("Linux", "x86_64")
        or driver is None
        or not all(which(tool) for tool in ("nm", "strip"))
    ):
        raise ValueError(
            "the layout witnesses require native Linux x86-64, Clang, nm and strip"
        )
    inventory = option_inventory(driver)
    if (
        "clang" not in inventory["compiler"].lower()
        or not inventory["target"].startswith("x86_64-")
        or not inventory["target"].endswith("-linux-gnu")
        or not _ADVERTISED <= inventory["options"].keys()
    ):
        raise ValueError(f"{driver} has no compatible Clang layout inventory")
    return driver, inventory


def _snapshot(
    library: Path, header: Path, driver: str, profile: Profile, version: str
) -> AbiSnapshot:
    return snapshot(
        library,
        [header],
        version=version,
        is_cxx=profile.language == "c++",
        backend="clang",
        gcc_options=" ".join(profile.flags),
        compiler=driver,
        public_dump=True,
    )


def _judge(
    before: AbiSnapshot, after: AbiSnapshot, profile: Profile, *, matched: bool
) -> dict[str, Any]:
    compared = CHECKER.judge(before, after)
    base = Profile(profile.standard, profile.optimization, ())
    expected = (
        "BREAKING" if matched and profile.layouts() != base.layouts() else "NO_CHANGE"
    )
    required = set()
    if matched:
        if profile.layouts()["CallPacket"] != base.layouts()["CallPacket"]:
            required.add("STRUCT_RETURN_CONVENTION_CHANGED")
        if profile.enum_width != base.enum_width:
            required.add("ENUM_UNDERLYING_SIZE_CHANGED")
    if (
        compared.verdict != expected
        or not required <= compared.kinds
        or expected == "NO_CHANGE"
        and compared.findings
    ):
        raise ValueError(
            f"{profile.name}: unexpected L2 result with matched={matched}: "
            f"{compared.verdict}, {sorted(compared.kinds)}; expected {expected}, {sorted(required)}"
        )
    return {
        "verdict": compared.verdict,
        "findings": sorted(
            (asdict(finding) for finding in compared.findings), key=json.dumps
        ),
    }


def _build_control(
    work: Path, directory: Path, driver: str, profile: Profile
) -> tuple[Path, AbiSnapshot]:
    directory.mkdir()
    obj = directory / "provider.o"
    compile_provider(driver, work, obj, profile)
    _, stripped = link_provider(driver, obj)
    return stripped, _snapshot(stripped, work / "api.h", driver, profile, "old")


def _observe(
    work: Path,
    directory: Path,
    driver: str,
    profile: Profile,
    client: Path,
    baseline: AbiSnapshot,
    default_results: dict[tuple[Profile, str], dict[str, Any]],
) -> dict[str, Any]:
    directory.mkdir()
    obj = directory / "provider.o"
    code, diagnostics = compile_provider(driver, work, obj, profile)
    artifact: dict[str, Any] = {"compile_exit": code, "provider": None}
    if code == 0:
        library, stripped = link_provider(driver, obj)
        header = work / "api.h"
        default = Profile(profile.standard, profile.optimization, ())
        exact_flags = _snapshot(stripped, header, driver, profile, "new")
        stripped_sha256 = fingerprint(stripped)
        # Each schedule owns its cache. A repeated default parse uses the
        # same header, compiler, options and exact bytes in that schedule.
        key = (default, stripped_sha256)
        if key not in default_results:
            default_flags = _snapshot(stripped, header, driver, default, "new")
            default_results[key] = _judge(
                baseline, default_flags, profile, matched=False
            )
        artifact["provider"] = {
            "object_sha256": fingerprint(obj),
            "dso_sha256": fingerprint(library),
            "stripped_sha256": stripped_sha256,
            "object_layout": observe_dwarf(obj, profile, "ET_REL"),
            "dso_layout": observe_dwarf(library, profile, "ET_DYN"),
            "frozen_client": observe_client(client, stripped, profile),
            "llvm_calls": observe_calls(driver, work, profile),
            "l2_matched_flags": _judge(baseline, exact_flags, profile, matched=True),
            "l2_default_flags": default_results[key],
        }
    return {
        "flags": list(profile.flags),
        "observation": {"diagnostics": diagnostics, **artifact},
        "artifact_observation": artifact,
    }


def replay(
    work: Path,
    cc: str,
    *,
    reference: dict[str, Any] | None = None,
    artifacts_only: bool = False,
    sample: tuple[Profile, ...] | None = None,
) -> dict[str, Any]:
    driver, inventory = _toolchain(cc)
    work = work.resolve()
    fixtures = work / "fixture"
    write_sources(fixtures)
    standards = sorted({p.standard for p in PROFILES})
    baseline_libs = {}
    baselines = {}
    for standard in standards:
        profile = Profile(standard, "-O2", ())
        library, snap = _build_control(fixtures, work / standard, driver, profile)
        baseline_libs[standard] = library
        baselines[standard] = snap
    client = freeze_client(driver, fixtures, baseline_libs["c11"])
    controls = {
        "frontend": "clang",
        "advertised_spellings": sorted(_ADVERTISED),
        "frozen_client_sha256": fingerprint(client),
        "same_profile": {
            standard: observe_client(
                client, baseline_libs[standard], Profile(standard, "-O2", ())
            )
            for standard in standards
        },
    }
    indices = {profile: index for index, profile in enumerate(PROFILES)}
    default_results: dict[tuple[Profile, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda p: _observe(
            fixtures,
            work / f"profile-{indices[p]}",
            driver,
            p,
            client,
            baselines[p.standard],
            default_results,
        ),
        compiler=inventory["compiler"],
        target=inventory["target"],
        controls=controls,
        reference=reference,
        artifacts_only=artifacts_only,
        sample=sample,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang-19", help="native Clang compiler driver")
    parser.add_argument(
        "--reference", type=Path, help="complete receipt to replay independently"
    )
    parser.add_argument(
        "--artifacts",
        action="store_true",
        help="certify the projection excluding compiler diagnostic text",
    )
    predicted = parser.add_mutually_exclusive_group()
    predicted.add_argument(
        "--predicted-artifacts",
        action="store_true",
        help="build the modeled artifact representatives without a reference",
    )
    predicted.add_argument(
        "--predicted-diagnostics",
        action="store_true",
        help="build the modeled representatives including diagnostic text",
    )
    args = parser.parse_args()
    schedule = None
    mode = None
    if args.predicted_artifacts:
        schedule, mode = artifact_schedule(), "predicted-artifacts"
    if args.predicted_diagnostics:
        schedule, mode = diagnostic_schedule(), "predicted-diagnostics"
    if schedule is not None and (args.reference is not None or args.artifacts):
        parser.error(f"--{mode} cannot be combined with --reference or --artifacts")
    reference = json.loads(args.reference.read_text()) if args.reference else None
    with tempfile.TemporaryDirectory(prefix="abiforge-clang-layout-") as temporary:
        report = replay(
            Path(temporary),
            args.cc,
            reference=reference,
            artifacts_only=args.artifacts,
            sample=schedule,
        )
    if mode is not None:
        report["mode"] = mode
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
