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

"""The inputs that choose a header surface and bind it to one binary (ADR-097).

``ParseClass`` is the small value an export table may contribute *before*
observation (ADR-097 D2): it picks which surface is parsed, never how a
declaration is recorded. ``ExportTable`` is everything ``bind()`` reads from
the binary. Both are plain values so the surface cache (D3) can key on them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum


class HeaderLanguage(StrEnum):
    C = "c"
    CXX = "c++"


class CxxAbiTarget(StrEnum):
    """The C++ ABI token the parse is pinned to; ``NONE`` leaves the
    toolchain default in place."""

    NONE = "none"
    ITANIUM = "itanium"
    MSVC = "msvc"


@dataclass(frozen=True)
class ParseClass:
    language: HeaderLanguage
    cxx_abi: CxxAbiTarget = CxxAbiTarget.NONE


@dataclass(frozen=True)
class ExportTable:
    """The export evidence of one binary, as the header binding reads it.

    ``no_binary_evidence`` marks a header-only dump: there is no export
    table, which is different from an empty one.
    """

    dynamic: frozenset[str] = frozenset()
    static: frozenset[str] = frozenset()
    no_binary_evidence: bool = False

    @classmethod
    def of(
        cls,
        dynamic: Iterable[str],
        static: Iterable[str],
        *,
        no_binary_evidence: bool = False,
    ) -> ExportTable:
        return cls(frozenset(dynamic), frozenset(static), no_binary_evidence)

    @property
    def is_empty(self) -> bool:
        return not (self.dynamic or self.static or self.no_binary_evidence)


#: The binding a neutral observation is parsed under.
NO_EXPORTS = ExportTable()
