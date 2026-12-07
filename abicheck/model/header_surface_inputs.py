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
        no_binary_evidence: bool = False,
    ) -> ExportTable:
        return cls(frozenset(dynamic), frozenset(static), no_binary_evidence)


#: The binding a neutral observation is parsed under.
NO_EXPORTS = ExportTable()


@dataclass(frozen=True)
class ExportLookup:
    """What binding needs to know about one declaration (ADR-097 D1).

    Everything here comes from the header AST alone; ``bind()`` combines it
    with an :class:`ExportTable`.

    ``candidates``: the spellings to look up, in order (the guessed mangled
    name, and for clang its Mach-O underscore form). Empty when the parser
    had no mangled name to look up.
    ``bare_name``: the declaration's unqualified name, matched second.
    ``linker_spelling``: the spelling the declaration is recorded under when
    it differs from the guess (a C-linkage override); a bare-name hit then
    is that spelling's own hit.
    ``public_without_export``: the declaration is public on header evidence
    alone (a user-declared public constructor/destructor with no mangled
    name, or a namespace-scope variable without internal linkage), so an
    absent export does not make it hidden.
    ``looked_up``: ``False`` when no export lookup is meaningful at all
    (a constructor/destructor castxml gave no mangled name); its export
    fact stays unknown.
    """

    candidates: tuple[str, ...]
    bare_name: str = ""
    linker_spelling: str | None = None
    public_without_export: bool = False
    looked_up: bool = True

    def __post_init__(self) -> None:
        # An empty spelling names no symbol; it must never match an export.
        object.__setattr__(self, "candidates", tuple(c for c in self.candidates if c))


@dataclass(frozen=True)
class SpellingLookup:
    """What the extern-"C" spelling rule needs about one declaration
    (ADR-097 D1, "B"). All of it comes from the header AST alone.

    castxml guesses a C++ mangling for every function and variable, even
    one with C linkage. ``bind()`` replaces ``guessed`` with ``bare_name``
    when the binary exports the bare name and not the guess, the declaration
    is at global scope (``candidate``), and its file is not provably C++.
    ``exempt_from_cxx_files``: a variable whose guess is the Itanium
    global-variable form, which no C++ compiler emits, so the file test does
    not apply.
    """

    guessed: str
    bare_name: str
    file: str
    candidate: bool
    exempt_from_cxx_files: bool = False


@dataclass(frozen=True)
class CxxFileEvidence:
    """Which header files are provably C++ (ADR-097 step 3).

    ``header_cxx``: files the header text alone proves C++ (a C++-only
    construct, or a declaration in a named namespace). ``guesses``: for every
    other file, the guessed manglings that differ from the declared name; a
    file one of those is exported from is C++ too, which only ``bind()`` can
    decide.
    """

    header_cxx: frozenset[str] = frozenset()
    guesses: tuple[tuple[str, frozenset[str]], ...] = ()
