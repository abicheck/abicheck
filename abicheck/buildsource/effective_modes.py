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

from collections.abc import Iterable

from .abi_flags import STANDARD_DEFAULT, standard_default
from .adapters.adapter_shared import derive_build_options
from .build_evidence import CompileUnit, Toolchain
from .effective_flags import sized_delete_default

__all__ = ["effective_modes"]

#: C has none of these modes.
_NOT_CXX = frozenset({"C", "OBJC"})


def effective_modes(
    key: str, units: Iterable[CompileUnit], toolchains: Iterable[Toolchain]
) -> set[str]:
    """The values of the mode *key* over *units*, defaults resolved per unit."""
    tools = list(toolchains)
    found: set[str] = set()
    for unit in units:
        if unit.language in _NOT_CXX:
            continue
        options = {
            o.key.partition(":")[0]: o.value for o in derive_build_options([unit])
        }
        value = options.get(key, "")
        if value in ("", STANDARD_DEFAULT):
            # An explicit value was recorded against the unit's own field.
            standard = unit.standard if value else options.get("std", "")
            value = standard_default(key, standard)
            if key == "sized_deallocation" and value == "on":
                value = sized_delete_default(unit, tools)
        found.add(value)
    return found
