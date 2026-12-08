"""Certify minimal replay schedules from complete native compiler observations."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any, Protocol, TypeVar


class _Profile(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def flags(self) -> tuple[str, ...]: ...


_ProfileT = TypeVar("_ProfileT", bound=_Profile)


def _signature(observation: dict[str, Any]) -> str:
    return json.dumps(observation, sort_keys=True)


def _certificate(profiles: Sequence[_Profile], rows: dict[str, Any]) -> dict[str, Any]:
    if len(profiles) != len(rows) or set(rows) != {
        profile.name for profile in profiles
    }:
        raise ValueError(
            "the certificate requires the complete declared profile domain"
        )
    joint: dict[str, str] = {}
    artifacts: dict[str, str] = {}
    joint_cover: dict[str, str] = {}
    artifact_cover: dict[str, str] = {}
    for profile in profiles:
        name = profile.name
        row = rows[name]
        if row["flags"] != list(profile.flags):
            raise ValueError(f"{name}: unexpected flags in reference evidence")
        signature = _signature(row["observation"])
        artifact = _signature(row["artifact_observation"])
        joint_cover[name] = joint.setdefault(signature, name)
        artifact_cover[name] = artifacts.setdefault(artifact, name)
    return {
        "profile_to_representative": joint_cover,
        "minimum_replacements": len(joint),
        "artifact_profile_to_representative": artifact_cover,
        "minimum_artifact_replacements": len(artifacts),
    }


def measure_schedule(
    profiles: tuple[_ProfileT, ...],
    observe: Callable[[_ProfileT], dict[str, Any]],
    *,
    compiler: str,
    target: str,
    controls: dict[str, Any],
    reference: dict[str, Any] | None,
    artifacts_only: bool,
) -> dict[str, Any]:
    """Rebuild one member of each observed class or measure its entire domain."""
    if reference is None:
        if artifacts_only:
            raise ValueError(
                "an artifact schedule requires complete reference evidence"
            )
        rows = {profile.name: observe(profile) for profile in profiles}
        certificate = _certificate(profiles, rows)
        mode = "reference"
    else:
        if (reference["compiler"], reference["target"], reference["mode"]) != (
            compiler,
            target,
            "reference",
        ) or reference["controls"] != controls:
            raise ValueError(
                "the reference must match the current toolchain and controls"
            )
        reference_rows = reference["rows"]
        certificate = _certificate(profiles, reference_rows)
        if certificate != reference["certificate"]:
            raise ValueError(
                "the reference certificate disagrees with its observations"
            )
        mapping, observation, mode = (
            ("artifact_profile_to_representative", "artifact_observation", "artifacts")
            if artifacts_only
            else ("profile_to_representative", "observation", "compact")
        )
        selected = set(certificate[mapping].values())
        rows = {
            profile.name: observe(profile)
            for profile in profiles
            if profile.name in selected
        }
        for name, row in rows.items():
            if _signature(row[observation]) != _signature(
                reference_rows[name][observation]
            ):
                raise ValueError(
                    f"{name}: rebuilt observation differs from complete reference"
                )

    return {
        "compiler": compiler,
        "target": target,
        "mode": mode,
        "controls": controls,
        "rows": rows,
        "certificate": certificate,
    }
