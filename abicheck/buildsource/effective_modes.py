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
"""What a language-dependent mode is in each source of a build.

``-std=c++20`` turns ``char8_t`` on and ``-std=c++11`` leaves it off, so an omitted
switch means something only together with the standard, and the compiler, of the
source that omits it.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import replace

from .abi_flags import STANDARD_DEFAULT, standard_default
from .adapters.adapter_shared import derive_build_options, extract_abi_relevant_flags
from .build_evidence import CompileUnit, Toolchain
from .effective_flags import language_standard, sized_delete_default

__all__ = ["effective_modes", "mode_changed", "recorded_modes"]

#: C has none of these modes.
_NOT_CXX = frozenset({"C", "OBJC"})


def effective_modes(
    key: str, units: Iterable[CompileUnit], toolchains: Iterable[Toolchain]
) -> list[tuple[str, str]]:
    """Each source of *units* with its value of the mode *key*, defaults resolved."""
    tools = list(toolchains)
    found: list[tuple[str, str]] = []
    for unit in units:
        if unit.language in _NOT_CXX:
            continue
        if unit.argv:
            # An older release may have stored the unit without the switch.
            flags = extract_abi_relevant_flags(unit.argv)
            unit = replace(unit, abi_relevant_flags=flags)
        options = {o.key: o.value for o in derive_build_options([unit])}
        value = options.get(key, STANDARD_DEFAULT)
        if value == STANDARD_DEFAULT:
            value = standard_default(key, language_standard(unit))
            if key == "sized_deallocation" and value == "on":
                value = sized_delete_default(unit, tools)
        found.append((unit.source, value))
    return found


def recorded_modes(key: str, options: Mapping[str, set[str]]) -> list[tuple[str, str]]:
    """The same for evidence that has options and names no source."""
    recorded = (options.get(k, set()) for k in ("std", "std:CXX", "std:OBJCXX"))
    standards = set().union(*recorded) or {""}
    return [
        ("", standard_default(key, standard) if value == STANDARD_DEFAULT else value)
        for value in sorted(options.get(key) or {STANDARD_DEFAULT})
        for standard in sorted(standards)
    ]


def _paired(
    old: dict[str, set[str]], new: dict[str, set[str]]
) -> Iterator[tuple[set[str], set[str]]]:
    """The modes of each source on both sides, the longest common path end first.

    Two releases are often built in two folders, next to sources that are not.
    """
    left = [dict(old), dict(new)]
    for depth in (None, 4, 3, 2, 1):
        ends: list[dict[str, set[str]]] = []
        for side in left:
            by_end: dict[str, set[str]] = {}
            for source in side:
                parts = source.replace("\\", "/").split("/")
                end = source if depth is None else "/".join(parts[-depth:])
                by_end.setdefault(end, set()).add(source)
            ends.append(by_end)
        for end in ends[0].keys() & ends[1].keys():
            sources = [by_end[end] for by_end in ends]
            yield (
                {mode for s in sources[0] for mode in left[0].pop(s)},
                {mode for s in sources[1] for mode in left[1].pop(s)},
            )


def mode_changed(
    old: Iterable[tuple[str, str]], new: Iterable[tuple[str, str]]
) -> bool:
    """Whether a source changed its mode, or the build has another set of modes.

    The set alone misses a source that joins one that had the mode before.
    """
    sides: list[dict[str, set[str]]] = []
    for modes in (old, new):
        by_source: dict[str, set[str]] = {}
        for source, value in modes:
            by_source.setdefault(source, set()).add(value)
        sides.append(by_source)
    before, after = (set().union(*side.values()) for side in sides)
    return before != after or any(one != two for one, two in _paired(*sides))
