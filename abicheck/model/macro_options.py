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
"""The ``-D`` and ``-U`` options of a compile command."""

from __future__ import annotations

import re
from collections.abc import Sequence

__all__ = ["macro_option"]

_DEFINE_RE = re.compile(r"^-D(.+?)(?:=(.*))?$")
_UNDEF_RE = re.compile(r"^-U(.+)$")


def macro_option(
    arg: str,
    arguments: Sequence[str],
    i: int,
    defines: dict[str, str | None],
    undefines: set[str],
) -> int:
    """Apply ``-DNAME[=V]``, ``-D NAME[=V]``, ``-UNAME`` or ``-U NAME`` at *i*.

    The last word on a macro counts, so it is never in both *defines* and
    *undefines*. Returns the index after the option, or *i* when *arg* is another
    option.
    """
    split = arg in ("-D", "-U") and i + 1 < len(arguments)
    after = i + 2 if split else i + 1
    if defined := _DEFINE_RE.match(arg):
        name, value = defined.group(1), defined.group(2)
    elif split and arg == "-D":
        name, _, text = arguments[i + 1].partition("=")
        value = text or None
    else:
        undefined = _UNDEF_RE.match(arg)
        if undefined is None and not split:
            return i
        name = undefined.group(1) if undefined else arguments[i + 1]
        defines.pop(name, None)
        undefines.add(name)
        return after
    defines[name] = value
    undefines.discard(name)
    return after
