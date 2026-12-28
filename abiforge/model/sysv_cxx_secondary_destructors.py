# SPDX-License-Identifier: Apache-2.0
"""Witnesses for independent complete and deleting adjustment thunks."""

from .sysv_cxx_vtt_lifetime import Profile

EXPORT_WITNESSES = (
    "secondary-complete-destructor-thunk-export",
    "secondary-deleting-destructor-thunk-export",
)
HIDDEN_WITNESSES = (
    "hidden-secondary-complete-destructor-slot",
    "hidden-secondary-deleting-destructor-slot",
)
VIRTUAL_EXPORT_WITNESSES = (
    "virtual-base-complete-destructor-thunk-export",
    "virtual-base-deleting-destructor-thunk-export",
)
VIRTUAL_HIDDEN_WITNESSES = (
    "hidden-virtual-base-complete-destructor-slot",
    "hidden-virtual-base-deleting-destructor-slot",
    "virtual-base-destructor-vcall-word",
)
SYMBOLS = ("_ZThn8_N1DD1Ev", "_ZThn8_N1DD0Ev")
VIRTUAL_SYMBOLS = ("_ZTv0_n24_N1DD1Ev", "_ZTv0_n24_N1DD0Ev")
ALTERNATES = ("complete_alternate", "deleting_alternate")
EQUIVALENTS = ("complete_equivalent", "deleting_equivalent")


def trace(profile: Profile, *, virtual: bool = False) -> tuple[int, int, int]:
    complete, deleting = profile
    if virtual:
        return (5312 if complete else 312, 63124 if deleting else 3124, 3124)
    return (5321 if complete else 321, 63214 if deleting else 3214, 3214)


def vcall_word(adjusted: bool) -> int:
    return 8 if adjusted else -8


def vcall_trace(adjusted: bool) -> tuple[int, int]:
    receiver = 2 if adjusted else 1
    return receiver, receiver
