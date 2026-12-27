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

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import replace

from .abi_flags import STANDARD_DEFAULT, standard_default
from .adapters.adapter_shared import derive_build_options, extract_abi_relevant_flags
from .build_evidence import CompileUnit, Toolchain
from .effective_flags import language_standard, sized_delete_default

__all__ = ["effective_modes", "mode_changed"]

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


def mode_changed(
    old: Sequence[tuple[str, str]], new: Sequence[tuple[str, str]]
) -> bool:
    """Whether a source changed its mode, or the build has another set of modes.

    A set alone misses a source that joins one that had the mode before.
    Without sources there is nothing that would explain a changed option.
    """
    if not old or not new:
        return True
    sides = []
    for modes in (old, new):
        by_source: dict[str, set[str]] = {}
        for source, value in modes:
            by_source.setdefault(source, set()).add(value)
        sides.append(by_source)
    before, after = sides
    values = [Counter(value for _, value in modes) for modes in (old, new)]
    if values[0].keys() != values[1].keys():
        return True
    if shared := before.keys() & after.keys():
        return any(before[source] != after[source] for source in shared)
    return len(old) == len(new) and values[0] != values[1]
