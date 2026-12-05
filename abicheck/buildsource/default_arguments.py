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
from collections.abc import Callable

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .source_abi import SourceEntity

_DEFAULT_ENTRY = re.compile(r"^\w+=")


def _default_values(value: str) -> list[str]:
    """The default expressions of a function, in parameter order.

    Both extractors spell ``value`` as comma-joined ``<key>=<expr>`` entries,
    one per defaulted parameter: clang keys them by position (``p1=3``),
    castxml by parameter name (``b=3``). The key is dropped: C++ defaults
    form a suffix of the parameter list, so entries are compared from the end
    (see :func:`_default_argument_changes`) and a parameter rename is not an
    edit. A default expression may hold a comma (``f(a, b)``), so an entry
    starts only at a ``<word>=`` token; anything else continues the previous
    entry's expression.
    """
    out: list[str] = []
    for part in value.split(",") if value else ():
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
            )
        )
    return out
