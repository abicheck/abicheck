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
"""What is in effect when one command line has several options about one thing.

Project flags are often followed by a distribution's. For most options the last
one counts. Sanitizers add up: each option adds or removes the names in its list.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from .build_evidence import CompileUnit, Toolchain

__all__ = [
    "clang_major",
    "effective_sanitizers",
    "language_standard",
    "sized_delete_default",
    "unit_sanitizers",
    "without_overridden",
]

_CLANG = re.compile(r"(?:[\w.-]+-)?clang(?:\+\+)?(?:-(\d+))?(?:\.exe)?")


def clang_major(unit: CompileUnit) -> int | None:
    """The major version in the name of the unit's Clang, 0 when it has none.

    ``None`` for another compiler. A launcher such as ``ccache`` may come first.
    """
    for word in unit.argv[:3]:
        if word.startswith("-"):
            break
        if found := _CLANG.fullmatch(PurePosixPath(word).name):
            return int(found[1] or 0)
    return None


def language_standard(unit: CompileUnit) -> str:
    """The unit's standard. That of ``/std:`` is only among its flags."""
    flags = (f for f in reversed(unit.abi_relevant_flags) if f.startswith("/std:"))
    return unit.standard or next(flags, "").partition(":")[2]


def sized_delete_default(unit: CompileUnit, toolchains: Iterable[Toolchain]) -> str:
    """What C++14 and later mean for sized deallocation in *unit* without a switch.

    ``on``, but ``off`` for a Clang before 19, and ``compiler default`` when the
    build does not say which Clang it used.
    """
    major = clang_major(unit)
    if major is None:
        return "on"
    if not major:
        majors = {
            tool.id: int(tool.version.partition(".")[0])
            for tool in toolchains
            if tool.compiler_id == "Clang" and tool.version[:1].isdigit()
        }
        if unit.compiler in majors:
            majors = {unit.compiler: majors[unit.compiler]}
        answers = {"off" if m < 19 else "on" for m in majors.values()}
        # Another target's Clang says nothing when they do not agree.
        return answers.pop() if len(answers) == 1 else "compiler default"
    return "off" if major < 19 else "on"


_ON, _OFF = "-fsanitize=", "-fno-sanitize="
#: A cap from ``-fpack-struct=4`` outlives ``-fno-pack-struct``; the caller knows.
_OWN_RULE = (_ON, _OFF, "-fpack-struct", "-fno-pack-struct")
_ALONE = (
    r"(?:kernel-|hw|kernel-hw)?address|(?:kernel-)?memory|thread|leak|dataflow|"
    r"fuzzer(?:-no-link)?|safe-stack|shadow-call-stack|scudo|pointer-(?:compare|subtract)"
)
#: Sanitizers that stand for several checks, and the names of those checks.
_GROUPS = {
    "undefined": re.compile(
        rf"(?!(?:{_ALONE}|undefined|integer|local-bounds|float-divide-by-zero)$|"
        r"unsigned-|implicit-|nullability|cfi).+"
    ),
    "integer": re.compile(
        r"(?:un)?signed-integer-overflow|integer-divide-by-zero|"
        r"(?:unsigned-)?shift(?:-\w+)?|implicit-.+"
    ),
    "implicit-conversion": re.compile(r"implicit-.+"),
    "nullability": re.compile(r"nullability-.+"),
    "bounds": re.compile(r"(?:array|local)-bounds"),
    "cfi": re.compile(r"cfi-.+"),
}


def _parts(names: set[str], groups: set[str]) -> set[str]:
    """Those of *names* that one of the *groups* has."""
    known = [_GROUPS[g] for g in groups & _GROUPS.keys()]
    return {n for n in names if any(part.fullmatch(n) for part in known)}


def effective_sanitizers(
    flags: Iterable[str], *, separate_vptr: bool = False
) -> tuple[str, str] | None:
    """The enabled sanitizers and the last option about them, ``None`` for none.

    A part taken away from a group stays visible: ``-fsanitize=undefined
    -fno-sanitize=vptr`` is ``undefined,-vptr``. With separate_vptr, the
    undefined group itself leaves vptr disabled (Clang 22).
    """
    enabled: set[str] = set()
    without: set[str] = set()
    last = None
    for flag in flags:
        if not flag.startswith((_ON, _OFF)):
            continue
        last = flag
        names = {name for name in flag.partition("=")[2].split(",") if name}
        if flag.startswith(_ON):
            enabled |= names - without
            without -= names | _parts(without, names)
        elif "all" in names:
            enabled, without = set(), set()
        else:
            enabled -= names
            without |= names
        without = _parts(without, enabled)
    if last is None:
        return None
    if separate_vptr and "undefined" in enabled:
        if "vptr" in enabled:
            enabled.remove("vptr")
        else:
            without.add("vptr")
    parts = [*sorted(enabled), *(f"-{name}" for name in sorted(without))]
    return ",".join(parts) or "none", last


def unit_sanitizers(unit: CompileUnit) -> tuple[str, str] | None:
    """Use the driver recorded by the build, independent of the host Clang."""
    return effective_sanitizers(
        unit.abi_relevant_flags, separate_vptr=(clang_major(unit) or 0) >= 22
    )


def _subject(flag: str) -> str:
    """What *flag* sets, empty when no later option replaces it."""
    if not flag.startswith(("-f", "-m")) or flag.startswith(_OWN_RULE):
        return ""
    name = flag.partition("=")[0]
    return name[:2] + name[2:].removeprefix("no-")


def without_overridden(flags: Iterable[str]) -> list[str]:
    """*flags* without sanitizers and without those that a later one replaces."""
    kept: dict[str, str] = {}
    for position, flag in enumerate(flags):
        if flag.startswith((_ON, _OFF)):
            continue
        subject = _subject(flag) or f"{position} {flag}"
        kept.pop(subject, None)
        kept[subject] = flag
    return list(kept.values())
