"""Certify compact Linux Clang bit-field option schedules with L2 evidence."""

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
from abiforge.model.clang_ms_bitfields import MS, NO_MS, PROFILES, Profile
from abiforge.model.compiler_inventory import option_inventory
from abiforge.model.compiler_packing import PACK
from abiforge.run.clang_ms_bitfield_fixture import (
    build_provider,
    fingerprint,
    freeze_client,
    observe_calls,
    observe_client,
    observe_dwarf,
    write_sources,
)
from abiforge.run.compiler_observation_schedules import measure_schedule

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_ADVERTISED = {MS, NO_MS, f"{PACK}=<value>"}


def _snap(
    library: Path, header: Path, cc: str, profile: Profile, version: str
) -> AbiSnapshot:
    return snapshot(
        library,
        [header],
        version=version,
        is_cxx=profile.language == "c++",
        backend="clang",
        gcc_options=" ".join(profile.flags),
        compiler=cc,
        public_dump=True,
    )


def _judge(
    baseline: AbiSnapshot, current: AbiSnapshot, profile: Profile, *, matched: bool
) -> dict[str, Any]:
    base_profile = Profile(profile.standard, profile.optimization, ())
    result = CHECKER.judge(baseline, current)
    changed = matched and profile.layouts() != base_profile.layouts()
    verdict = "BREAKING" if changed else "NO_CHANGE"
    if result.verdict != verdict or (not changed and result.findings):
        raise ValueError(
            f"{profile.name}: L2 with matched={matched} gave {result.verdict}, "
            f"expected {verdict}: {sorted(result.kinds)}"
        )
    if changed and not result.kinds.intersection(
        ("TYPE_SIZE_CHANGED", "TYPE_ALIGNMENT_CHANGED", "TYPE_FIELD_OFFSET_CHANGED")
    ):
        raise ValueError(f"{profile.name}: no record size, alignment or offset finding")
    return {
        "verdict": result.verdict,
        "findings": sorted(
            (asdict(finding) for finding in result.findings), key=json.dumps
        ),
    }


def _observe(
    driver: str,
    fixtures: Path,
    out: Path,
    client: Path,
    profile: Profile,
    baseline: AbiSnapshot,
    default_results: dict[tuple[Profile, str], dict[str, Any]],
) -> dict[str, Any]:
    obj, library, stripped, diagnostics = build_provider(driver, fixtures, out, profile)
    stripped_digest = fingerprint(stripped)
    api_header = fixtures / "api.h"
    default_profile = Profile(profile.standard, profile.optimization, ())
    default_key = (default_profile, stripped_digest)
    if default_key not in default_results:
        untuned = _snap(stripped, api_header, driver, default_profile, "new")
        default_results[default_key] = _judge(baseline, untuned, profile, matched=False)
    matched = _snap(stripped, api_header, driver, profile, "new")
    artifact = {
        "object_sha256": fingerprint(obj),
        "dso_sha256": fingerprint(library),
        "stripped_sha256": stripped_digest,
        "object_layout": observe_dwarf(obj, profile),
        "dso_layout": observe_dwarf(library, profile),
        "frozen_client": observe_client(client, stripped, profile),
        "llvm_calls": observe_calls(driver, fixtures, profile),
        "l2_matched_flags": _judge(baseline, matched, profile, matched=True),
        "l2_default_flags": default_results[default_key],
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
    driver = which(cc)
    if platform.system() != "Linux" or platform.machine() != "x86_64" or driver is None:
        raise ValueError("the bit-field campaign requires native Clang on Linux x86-64")
    inventory = option_inventory(driver)
    if (
        "clang" not in inventory["compiler"].lower()
        or not inventory["target"].startswith("x86_64-")
        or not inventory["target"].endswith("-linux-gnu")
        or not _ADVERTISED <= inventory["options"].keys()
    ):
        raise ValueError(f"{driver} has no compatible Clang bit-field inventory")
    work = work.resolve()
    fixtures = work / "fixture"
    write_sources(fixtures)
    baselines = {}
    libraries = {}
    for standard in ("c11", "c++17"):
        profile = Profile(standard, "-O2", ())
        _, _, library, _ = build_provider(driver, fixtures, work / standard, profile)
        libraries[standard] = library
        baselines[standard] = _snap(library, fixtures / "api.h", driver, profile, "old")
    client = freeze_client(driver, fixtures, libraries["c11"])
    controls = {
        "frontend": "clang",
        "advertised_spellings": sorted(_ADVERTISED),
        "frozen_client_sha256": fingerprint(client),
        "same_profile": {
            standard: observe_client(client, library, Profile(standard, "-O2", ()))
            for standard, library in libraries.items()
        },
    }
    indices = {profile: index for index, profile in enumerate(PROFILES)}
    default_results: dict[tuple[Profile, str], dict[str, Any]] = {}
    return measure_schedule(
        PROFILES,
        lambda p: _observe(
            driver,
            fixtures,
            work / f"profile-{indices[p]}",
            client,
            p,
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
    parser.add_argument("--reference", type=Path, help="complete reference receipt")
    parser.add_argument(
        "--artifacts",
        action="store_true",
        help="use the projection excluding compiler diagnostic text",
    )
    args = parser.parse_args()
    reference = json.loads(args.reference.read_text()) if args.reference else None
    with tempfile.TemporaryDirectory(prefix="abiforge-clang-ms-bitfields-") as work:
        report = replay(
            Path(work), args.cc, reference=reference, artifacts_only=args.artifacts
        )
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
