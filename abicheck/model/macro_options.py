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
"""The macro options of a compile command, and the operands that only look like one."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence

__all__ = [
    "OPERAND_OPTIONS",
    "macro_option",
    "options_only",
    "own_macros",
    "without_macros",
]

#: Options whose next argument is a file or a name, never another option.
OPERAND_OPTIONS = frozenset(
    "-o -MF -MT -MQ -MJ -I -isystem -iquote -idirafter -iprefix -iwithprefix "
    "-iwithprefixbefore -isysroot -include -imacros -include-pch -D -U -L -B -T "
    "-Xclang -Xlinker -Xassembler -Xpreprocessor /I /D /U /FI".split()
)

#: Options that hand the next argument to the preprocessor.
_FORWARDS = frozenset({"-Xpreprocessor", "-Xclang"})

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


def options_only(argv: Sequence[str], *, msvc: bool = False) -> list[str]:
    """*argv* without operands: the ``-Os`` of ``-I -Os`` is a directory."""
    kept: list[str] = []
    skip = False
    for arg in argv:
        if skip:
            skip = False
            continue
        kept.append(arg)
        # ``cl`` has no dependency options: its ``-MT`` is the static runtime.
        skip = arg in OPERAND_OPTIONS and not (msvc and arg.startswith("-M"))
    return kept


def own_macros(argv: Sequence[str], *, msvc: bool = False) -> set[str]:
    """The macros *argv* defines or undefines with ``-D``/``-U`` or ``/D``/``/U``."""
    found: set[str] = set()
    forwarded: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        macro = arg[:2] in ("-D", "-U", "/D", "/U")
        if arg in OPERAND_OPTIONS and not (msvc and arg.startswith("-M")):
            body = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if arg in _FORWARDS:
                forwarded.append(body)
        else:
            body = arg[2:]
            i += 1
        if arg.startswith("-Wp,"):
            found |= own_macros(arg.split(",")[1:])
        elif macro:
            found.add(re.split(r"[=#(]", body, maxsplit=1)[0])
    if forwarded:
        found |= own_macros(forwarded)
    return found - {""}


def without_macros(argv: Sequence[str], names: Collection[str]) -> list[str]:
    """*argv* less the ``-D`` and ``-U`` options for the macros *names*,
    also where another option hands them to the preprocessor."""
    kept: list[str] = []
    i = 0
    while i < len(argv):
        option = list(argv[i : i + 2 if argv[i] in OPERAND_OPTIONS else i + 1])
        i += len(option)
        if option[0].startswith("-Wp,"):
            left = without_macros(option[0].split(",")[1:], names)
            kept += [",".join(["-Wp", *left])] if left else []
            continue
        if option[0] in _FORWARDS:
            if option[-1] in OPERAND_OPTIONS and argv[i : i + 1] == option[:1]:
                # ``-Xclang -D -Xclang NAME`` hands over an option and its operand.
                option += argv[i : i + 2]
                i += 2
            if own_macros(option).isdisjoint(names):
                kept += option
            continue
        if option[0][:2] not in ("-D", "-U") or own_macros(option).isdisjoint(names):
            kept += option
    return kept
