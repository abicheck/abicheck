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

from .build_evidence import BuildEvidence, CompileUnit

__all__ = [
    "clang_major",
    "default_sized_delete",
    "effective_sanitizers",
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


def default_sized_delete(build: BuildEvidence) -> str:
    """What C++14 and later mean for sized deallocation without a switch.

    ``on``, but ``off`` for a Clang before 19, and ``compiler default`` when the
    build does not say which Clang it used.
    """
    majors = {m for unit in build.compile_units if (m := clang_major(unit)) is not None}
    if not majors:
        return "on"
    versions = {
        int(tool.version.partition(".")[0])
        for tool in build.toolchains
        if tool.compiler_id == "Clang" and tool.version[:1].isdigit()
    }
    known = (majors - {0}) | versions if 0 in majors else majors
    if not known or known == {0}:
        return "compiler default"
    return "off" if min(known) < 19 else "on"


_ON, _OFF = "-fsanitize=", "-fno-sanitize="
#: A cap from ``-fpack-struct=4`` outlives ``-fno-pack-struct``; the caller knows.
_OWN_RULE = (_ON, _OFF, "-fpack-struct", "-fno-pack-struct")


def effective_sanitizers(flags: Iterable[str]) -> tuple[str, str] | None:
    """The enabled sanitizers and the last option about them, ``None`` for none.

    Taking away a part of a group, as in ``-fsanitize=undefined
    -fno-sanitize=vptr``, leaves the group.
    """
    enabled: set[str] = set()
    last = None
    for flag in flags:
        if not flag.startswith((_ON, _OFF)):
            continue
        last = flag
        names = {name for name in flag.partition("=")[2].split(",") if name}
        if flag.startswith(_ON):
            enabled |= names
        else:
            enabled = set() if "all" in names else enabled - names
    if last is None:
        return None
    return ",".join(sorted(enabled)) or "none", last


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
