# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Default-argument edits seen by L4 source replay (ADR-030 D6, 2026-12-05).

A default argument is substituted at the caller's compile time, so replay
classifies each defaulted parameter the way the header tier does: gaining one
is not a change, a changed value is ``default_argument_changed`` (COMPATIBLE,
the variant of ``param_default_value_changed``), and a removed one is
``param_default_value_removed`` (API_BREAK).
"""

from __future__ import annotations

import re
import string
from collections.abc import Callable

from ..demangle import demangle
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .source_abi import SourceEntity

#: An entry key: clang's ``p<i>``, castxml's parameter name, or castxml's empty
#: name for an unnamed parameter (``=1``).
_DEFAULT_ENTRY = re.compile(r"^\w*=(?!=)")
_OPEN, _CLOSE = "([{", ")]}"


def _is_digit_separator(value: str, i: int) -> bool:
    """Whether the ``'`` at *i* separates digits (``1'000``, ``0x1'F``).

    A character literal never follows a digit directly; its only prefixes are
    ``L``, ``u``, ``U`` and ``u8``, and ``u8`` is the one that ends in a digit.
    """
    if i == 0 or value[i - 1] not in string.hexdigits:
        return False
    return not (
        value[i - 1] == "8"
        and value[i - 2 : i] == "u8"
        and (i < 3 or not value[i - 3].isalnum())
    )


def _top_level_parts(value: str) -> list[str]:
    """*value* split at commas outside brackets and string/char literals.

    A default expression may hold a comma in a call (``g(1, 2)``), an
    initializer (``{1, 2}``) or a literal (``"a,b=2"``); none of those may
    start or end an entry.
    """
    parts: list[str] = []
    depth, quote, escaped, start = 0, "", False, 0
    for i, ch in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch == "'" and _is_digit_separator(value, i):
            continue
        elif ch in "\"'":
            quote = ch
        elif ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(depth - 1, 0)
        elif ch == "," and depth == 0:
            parts.append(value[start:i])
            start = i + 1
    parts.append(value[start:])
    return parts


def _default_values(value: str) -> list[str]:
    """The default expressions of a function, in parameter order.

    Both extractors spell ``value`` as comma-joined ``<key>=<expr>`` entries,
    one per defaulted parameter: clang keys them by position (``p1=3``),
    castxml by parameter name (``b=3``, ``=3`` when unnamed). The key is
    dropped: C++ defaults form a suffix of the parameter list, so entries are
    compared from the end (see :func:`default_argument_changes`) and a
    parameter rename is not an edit. Commas inside brackets or literals never
    split (:func:`_top_level_parts`); a top-level piece with no key (a
    template argument list, ``std::pair<int, int>()``) continues the previous
    entry's expression.
    """
    out: list[str] = []
    for part in _top_level_parts(value) if value else ():
        if _DEFAULT_ENTRY.match(part):
            out.append(part.partition("=")[2])
        elif not out:
            out.append(part)  # an unkeyed spelling: the whole entry is the value
        else:
            out[-1] += "," + part
    return out


def default_argument_changes(
    name: str,
    ov: SourceEntity,
    nv: SourceEntity,
    loc: Callable[[SourceEntity], str],
) -> list[Change]:
    """One finding per kind of default-argument edit, with the header tier's
    meaning (ADR-030 D6, 2026-12-05 amendment).

    A default is substituted at the caller's compile time. Gaining one breaks
    nothing and is not reported (the header tier's convention). A changed value
    reaches only recompiled callers, which still compile: COMPATIBLE
    (``default_argument_changed``, the replay twin of
    ``param_default_value_changed``). A removed default makes a call that
    omitted the argument fail to compile: ``param_default_value_removed``
    (API_BREAK), the kind the header tier reports for the same fact.
    """
    old, new = _default_values(ov.value), _default_values(nv.value)
    # Defaults are a suffix of the (unchanged) parameter list: align from the end.
    removed = max(len(old) - len(new), 0)
    common = min(len(old), len(new))
    changed = [i for i in range(1, common + 1) if old[-i] != new[-i]]
    out: list[Change] = []
    # The overload, so a twin pairs f(int) with f(int) and never with f(double).
    overload = demangle(nv.mangled_name) if nv.mangled_name else None
    if removed:
        out.append(
            Change(
                kind=ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
                symbol=name,
                description=(
                    f"Default argument of {name!r} removed "
                    f"({removed} fewer): {ov.value!r} -> {nv.value!r}. "
                    "Calls that omitted the argument no longer compile."
                ),
                old_value=ov.value,
                new_value=nv.value,
                source_location=loc(nv),
                demangled_symbol=overload,
            )
        )
    if changed:
        out.append(
            Change(
                kind=ChangeKind.DEFAULT_ARGUMENT_CHANGED,
                symbol=name,
                description=(
                    f"Default argument of {name!r} changed: "
                    f"{ov.value!r} -> {nv.value!r}. Newly compiled callers "
                    "that omit the argument get a different value; existing "
                    "binaries keep the old one."
                ),
                old_value=ov.value,
                new_value=nv.value,
                source_location=loc(nv),
                demangled_symbol=overload,
            )
        )
    return out
