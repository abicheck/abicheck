"""Validate concrete GCC 14.2 ABI selectors before reusing vector probe results."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from abiforge.model.compiler_option_interactions import VECTOR_SYMBOLS, Profile
from abiforge.model.gcc_abi_version_values import (
    PROFILES,
    REPRESENTATIVES,
    VersionProfile,
    byte_cover,
)
from abiforge.run.compiler_option_interactions import (
    build_vector_provider,
    freeze_vector_clients,
    native_gcc,
    observe_vector_provider,
)
from abiforge.run.single_factors import run


def _build_profile(
    directory: Path, cc: str, profile: VersionProfile
) -> tuple[Path, dict[str, bool]]:
    library, result = build_vector_provider(directory, cc, profile.flags(), 73)
    warned = "[-Wabi]" in result.stderr
    fallback = "not supported, using =2" in result.stderr
    primary, _ = profile.symbol_key()
    warning_symbol = {None: primary, 2: VECTOR_SYMBOLS[3], 4: VECTOR_SYMBOLS[4]}[
        profile.warning
    ]
    diagnostic_expected = primary != warning_symbol
    if warned != diagnostic_expected or fallback != (profile.compatibility == 1):
        raise ValueError(f"{profile.name}: unexpected ABI diagnostics {result.stderr}")
    return library, {"mangling_warning": warned, "compatibility_fallback": fallback}


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    if run([cc, "-dumpfullversion"], None).stdout.strip() != "14.2.0":
        raise ValueError("this concrete version grid uses the GCC 14.2.0 ABI inventory")
    work = work.resolve()
    baselines, controls = freeze_vector_clients(work, cc)
    rejected, result = build_vector_provider(
        work / "rejected-abi-1", cc, ("-fabi-version=1",), 73, check=False
    )
    if (
        result.returncode != 1
        or "no longer supported" not in result.stderr
        or rejected.exists()
    ):
        raise ValueError(
            f"expected primary ABI version 1 rejection, got {result.returncode}: {result.stderr}"
        )

    cover = byte_cover()
    artifacts = {}
    measurements = {}
    rows: dict[str, Any] = {}
    for profile in REPRESENTATIVES:
        library, diagnostics = _build_profile(work / profile.name, cc, profile)
        artifact = library.read_bytes()
        digest = hashlib.sha256(artifact).hexdigest()
        artifacts[profile] = (artifact, digest)
        assert profile.primary is not None and profile.compatibility is not None
        observation = observe_vector_provider(
            library, Profile(profile.primary, profile.compatibility), baselines
        )
        measurements[profile.name] = observation
        rows[profile.name] = {
            "flags": profile.flags(),
            "provider_sha256": digest,
            "diagnostics": diagnostics,
        }

    if len({artifact for artifact, _ in artifacts.values()}) != len(REPRESENTATIVES):
        raise ValueError(
            "two selected primary/export profiles emitted the same ELF bytes"
        )
    unique_exports: dict[tuple[str, ...], dict[str, Any]] = {}
    for profile in REPRESENTATIVES:
        _, exports = profile.symbol_key()
        observation = measurements[profile.name]
        if unique_exports.setdefault(exports, observation) != observation:
            raise ValueError(
                f"{profile.name}: joint observation differs within one export set"
            )

    if not compact:
        for profile in PROFILES:
            if profile in artifacts:
                continue
            library, diagnostics = _build_profile(work / profile.name, cc, profile)
            expected, digest = artifacts[cover[profile]]
            if library.read_bytes() != expected:
                raise ValueError(
                    f"profile {profile.name} differs from byte representative {cover[profile].name}"
                )
            rows[profile.name] = {
                "flags": profile.flags(),
                "provider_sha256": digest,
                "diagnostics": diagnostics,
            }
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "controls": controls,
        "rejected_primary_value": 1,
        "rows": rows,
        "measurements": measurements,
        "certificate": {
            "profile_to_representative": {
                profile.name: rep.name for profile, rep in cover.items()
            },
            "minimum_replacements": len(artifacts),
            "export_observation_classes": len(unique_exports),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
