# SPDX-License-Identifier: Apache-2.0
"""Which appended assertions a compiler rejected.

A completion pass adds one line for each specialization to the driver file and
drops the lines the compiler's errors name. A warning names a line too: clang
prints one for ``SimpleData<float, 18446744073709551615>``, whose literal fits
no signed type. Counting it dropped a valid class whenever another line failed.
"""

from __future__ import annotations

import re

__all__ = ["rejected_driver_lines"]

#: ``-fdiagnostics-color=always`` puts these between a location and ``error``.
_COLOUR = re.compile(r"\x1b\[[0-9;]*[mK]")

_DIAGNOSTIC = re.compile(r":\d+(?::\d+)?: (?:fatal )?(error|warning)\b")
#: What GCC prints before the diagnostic it belongs to; a note comes after it.
_LEADS = re.compile(
    r"\brequired (?:from|by)\b|\bIn (?:instantiation|substitution) of\b"
)


def rejected_driver_lines(text: str, location: re.Pattern[str]) -> set[int]:
    """Lines of the driver file an error of *text* names, in itself, in a note
    after it or in the instantiation chain before it.

    *location* matches a place in the driver file, its group 1 the line number.
    """
    rejected: set[int] = set()
    leading: set[int] = set()
    in_error = False
    for line in _COLOUR.sub("", text).splitlines():
        found = {int(number) for number in location.findall(line)}
        said = _DIAGNOSTIC.search(line)
        if said is not None:
            in_error = said.group(1) == "error"
            found |= leading
            leading = set()
        elif ": note: " in line:
            leading = set()  # the chain before GCC's note is the note's
        elif _LEADS.search(line):
            leading |= found
            continue
        elif line.startswith("In file included from "):
            continue
        if in_error:
            rejected |= found
    return rejected
