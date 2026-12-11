# SPDX-License-Identifier: Apache-2.0
"""Apply a client's ``profile-map`` to ``release.libraries`` (one rule for
``capture-baselines``, ``compare-clients`` and their dump/compare workers)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class ProfileSelectionError(ValueError):
    """A ``profile-map`` names a profile no library is assigned."""


def select_release_profiles(
    libraries: Mapping[str, Mapping[str, Any]], profile_map: Mapping[str, str]
) -> dict[str, tuple[str, str]]:
    """``{library: (assigned profile, selected profile)}`` for every library
    ``release.libraries`` assigns a profile.

    A client's ``profile-map`` replaces a profile only for the libraries
    assigned that source profile; every other library keeps its own (the
    oneDAL SYCL libraries keep their ``-fsycl`` profile when the CPU
    libraries move from native Clang to GCC). A map entry naming a profile
    no library is assigned is an error, not a silent no-op.
    """
    assigned = {
        library: str(spec["profiles"][0])
        for library, spec in libraries.items()
        if spec.get("profiles")
    }
    unused = set(profile_map) - set(assigned.values())
    if unused:
        raise ProfileSelectionError(
            f"profile-map source profiles not assigned in release.libraries: {', '.join(sorted(unused))}"
        )
    return {
        library: (name, profile_map.get(name, name))
        for library, name in assigned.items()
    }
