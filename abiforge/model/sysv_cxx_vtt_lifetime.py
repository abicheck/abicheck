# SPDX-License-Identifier: Apache-2.0
"""Independent retargeting of the VTT entries used by two lifetime probes."""

from itertools import product

from .sysv_cxx_vtt_dispatch import Kind

NAMED_WITNESS = "cxx-named-vtt-lifetime-dispatch"
STRIPPED_WITNESS = "cxx-stripped-vtt-lifetime-dispatch"

Profile = tuple[bool, bool]
PROFILES: tuple[Profile, ...] = tuple(product((False, True), (False, True)))
EDITS = tuple(product(PROFILES, repeat=2))


def label(profile: Profile) -> str:
    construction, destruction = profile
    return f"{int(construction)}{int(destruction)}"


def phases(profile: Profile) -> tuple[int, int, int]:
    construction, destruction = profile
    return (10 if construction else 20, 30, 10 if destruction else 40)


def direction(old: bool, new: bool) -> Kind:
    if old == new:
        return "unchanged"
    return "reverse" if old else "forward"
