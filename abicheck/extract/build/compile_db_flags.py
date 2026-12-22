# SPDX-License-Identifier: Apache-2.0
"""Preserve ABI switches when projecting compile database entries onto headers."""

from __future__ import annotations

import logging
import re

_VISIBILITY_RE = re.compile(r"^-fvisibility=(.+)$")

#: ABI-relevant flags forwarded verbatim from a matched compile-DB entry into
#: the header frontend. Keep these in sync with buildsource.abi_flags.
#: Both enabling and disabling options must survive in command order,
#: otherwise a late cancellation changes the public layout on replay.
_ABI_EXTRA_PREFIXES = (
    "-fabi-version=",
    "-fpack-struct=",
    "-fms-extensions",
    "-fno-exceptions",
    "-fno-rtti",
    "-fexceptions",
    "-frtti",
    "-stdlib=",
    "-m32",
    "-m64",
    "-march=",
    "-mtune=",
    "-mabi=",
    "-mfloat-abi=",
    "-mfpmath=",
    "-fshort-enums",
    "-fno-short-enums",
    "-fshort-wchar",
    "-fsigned-char",
    "-funsigned-char",
)


_CALL_FLAGS = frozenset(
    {
        "-mrtd",
        "-mno-rtd",
        "-freg-struct-return",
        "-fpcc-struct-return",
        "-malign-double",
        "-mno-align-double",
        "-mlong-double-64",
        "-mlong-double-80",
        "-mlong-double-128",
        "-fdefine-target-os-macros",
        "-fno-define-target-os-macros",
    }
)
_CALL_VALUE = re.compile(
    r"-mregparm=[0-3]|-fclang-abi-compat=(?:latest|[0-9]+(?:\.[0-9]+)?)"
)


def _is_call_option(arg: str) -> bool:
    return arg in _CALL_FLAGS or _CALL_VALUE.fullmatch(arg) is not None


def is_abi_extra_flag(arg: str) -> bool:
    """Return True for ABI-relevant flags that should be forwarded as extra_flags."""
    return (
        bool(_VISIBILITY_RE.match(arg))
        or arg.startswith(_ABI_EXTRA_PREFIXES)
        or _is_call_option(arg)
        or arg in {"-fno-short-wchar", "-fpack-struct", "-fno-pack-struct"}
    )


def merge_extra_flags(
    contexts: list[tuple[str | None, list[str]]],
) -> tuple[list[str], bool]:
    """Avoid inventing a call convention when no source includes the header.

    Legacy options keep the existing first-seen union. Replay the new
    switches only for a shared ordered history, including repeated settings.
    """
    histories = {
        (target, tuple(f for f in flags if f in ("-m32", "-m64") or _is_call_option(f)))
        for target, flags in contexts
    }
    omitted = len(histories) > 1 and any(
        _is_call_option(f) for _, flags in histories for f in flags
    )
    if omitted:
        logging.getLogger(__name__).warning(
            "Conflicting ABI options in compile database fallback. Omitting call options and their Clang call evidence. "
            "Select a matching translation unit with build.compile_db_filter in .abicheck.yml."
        )
    seen: set[str] = set()
    merged = []
    for index, (_, flags) in enumerate(contexts):
        for flag in flags:
            if _is_call_option(flag):
                if index == 0 and len(histories) == 1:
                    merged.append(flag)
            elif flag not in seen:
                seen.add(flag)
                merged.append(flag)
    return merged, omitted
