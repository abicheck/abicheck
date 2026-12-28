# SPDX-License-Identifier: Apache-2.0
"""Retarget the same base constructor's VTT entry on two construction routes."""

from .sysv_cxx_vtt_lifetime import Profile

EXPORTED_WITNESS = "cxx-exported-nested-vtt-routes"
LOCAL_WITNESS = "cxx-local-nested-vtt-routes"


def trace(profile: Profile) -> tuple[int, int, int, int, int, int]:
    nested, standalone = profile
    return (10 if standalone else 20, 30, 30, 10 if nested else 20, 30, 40)
