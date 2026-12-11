# SPDX-License-Identifier: Apache-2.0
"""Load a client matrix once for both ``capture-baselines`` and ``compare-clients``.

One loader resolves the shared or per-client config, relative paths, client
names and ``profile-map`` entries, so creating a baseline and comparing
against it read the same matrix the same way. A capture does not need the
baseline the matrix points at to exist yet (it is creating it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from yaml import YAMLError

from ..model.yaml_strict import load_strict_yaml
from .client_matrix import ClientProfile

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class ClientMatrixError(ValueError):
    """The matrix file is unreadable or malformed (a usage error)."""


@dataclass(frozen=True)
class ClientMatrix:
    path: Path
    clients: tuple[ClientProfile, ...]
    #: Every file the matrix reads (matrix, configs, existing baselines).
    inputs: frozenset[Path]


def load_client_matrix(path: Path, *, require_baselines: bool = True) -> ClientMatrix:
    """Parse *path*; *require_baselines* ``False`` skips the baseline-file check."""
    try:
        specs = load_strict_yaml(path.read_text(encoding="utf-8"), error=ValueError)
    except (OSError, ValueError, YAMLError) as exc:
        raise ClientMatrixError(str(exc)) from exc
    if not isinstance(specs, dict) or not specs:
        raise ClientMatrixError("Expected a nonempty mapping of client names")
    shared_config = None
    inputs = {path.resolve()}
    if isinstance(specs.get("config"), str):
        if (
            set(specs) != {"config", "clients"}
            or not isinstance(specs["clients"], dict)
            or not specs["clients"]
        ):
            raise ClientMatrixError(
                "Expected a shared config and a nonempty clients mapping"
            )
        shared_config = _file(path, "config", specs["config"])
        inputs.add(shared_config.resolve())
        specs = specs["clients"]
    clients = []
    for name, spec in specs.items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ClientMatrixError(f"Invalid client name {name!r}")
        required = {"baseline", "config"} if shared_config is None else {"baseline"}
        optional = (
            {"baseline-member"}
            if shared_config is None
            else {"baseline-member", "profile-map"}
        )
        if (
            not isinstance(spec, dict)
            or not required <= set(spec) <= required | optional
        ):
            raise ClientMatrixError(
                f"{name}: expected {', '.join(sorted(required))} with optional {', '.join(sorted(optional))}"
            )
        baseline = _file(
            path, f"{name}: baseline", spec["baseline"], must_exist=require_baselines
        )
        config = shared_config or _file(path, f"{name}: config", spec["config"])
        inputs.add(config.resolve())
        if baseline.is_file():
            inputs.add(baseline.resolve())
        profile_map = spec.get("profile-map", {})
        if not isinstance(profile_map, dict) or any(
            not isinstance(key, str)
            or not key.strip()
            or not isinstance(value, str)
            or not value.strip()
            for key, value in profile_map.items()
        ):
            raise ClientMatrixError(
                f"{name}: profile-map must map nonempty profile names"
            )
        member = spec.get("baseline-member")
        if "baseline-member" in spec and (
            not isinstance(member, str) or not _NAME.fullmatch(member)
        ):
            raise ClientMatrixError(
                f"{name}: baseline-member must be an archive filename"
            )
        clients.append(
            ClientProfile(name, baseline, config, member, tuple(profile_map.items()))
        )
    return ClientMatrix(path, tuple(clients), frozenset(inputs))


def _file(matrix: Path, label: str, value: object, *, must_exist: bool = True) -> Path:
    if not isinstance(value, str) or not value:
        raise ClientMatrixError(f"Invalid {label} file {value!r}")
    resolved = matrix.parent / value
    if must_exist and not resolved.is_file():
        raise ClientMatrixError(f"Invalid {label} file {value!r}")
    return resolved
