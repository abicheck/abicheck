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

"""Qualifiers inside the declarator of a pointer to a pointer to a function.

``int (**)(int)`` and ``int (*const *)(int)`` differ in a pointee's ``const``
as ``int **`` and ``int *const *`` do, but the qualifier stands inside the
parenthesized group, where a scan of the spelling's own ``*`` never looks.
"""

from __future__ import annotations

import re

__all__ = ["callable_pointer_levels", "without_result_marker"]

#: The class of a pointer to member. It starts with no space and, inside the
#: group, with no qualifier: each alternative of the repetition below then begins
#: with text no other takes, so that it cannot backtrack exponentially.
_OWNER = r"(?:[\w:<>,][\w:<>, ]*)?::\s*"
#: The group of a callable declarator: operators and their qualifiers.
_GROUP = re.compile(
    rf"\(\s*(?P<group>(?:{_OWNER})?[*&^](?:[*&^\s]|const\b|volatile\b|"
    rf"(?!(?:const|volatile)\b){_OWNER}\*)*)\)(?=\s*\()"
)
#: clang spells the result of ``int (*f(char))(int)`` as ``int (*())(int)``:
#: the empty list marks where the function's own parameters stood.
_MARKER = re.compile(rf"(\(\s*(?:{_OWNER})?[*&^][^()]*)\(\)\s*\)")
_TOKEN = re.compile(r"::\s*\*|\*|&&|&|\^|const\b|volatile\b")

Levels = tuple[frozenset[tuple[str, int]], int]


def without_result_marker(spelling: str | None) -> str | None:
    """*spelling* as the type it is, when clang read it off a function."""
    return _MARKER.sub(r"\1)", spelling) if spelling else spelling


def _parts(spelling: str) -> tuple[str, str, str] | None:
    """What stands before, in and behind the first callable group."""
    found = _GROUP.search(spelling)
    if found is None:
        return None
    before, behind = spelling[: found.start()], spelling[found.end() :]
    return before.strip(), found["group"], behind.strip()


def _levels(group: str) -> Levels:
    level = 0
    found: set[tuple[str, int]] = set()
    for token in _TOKEN.findall(group):
        if token in ("const", "volatile"):
            found.add((token, level))
        else:
            level += 1
    return frozenset(q for q in found if q[1] < level), level


def callable_pointer_levels(old: str, new: str) -> tuple[Levels, Levels] | None:
    """Each side's ``({(qualifier, level)}, levels)`` when *old* and *new*
    are pointers to one callable type and differ in qualifiers alone.

    Level 0 is the function, level *k* the *k*-th pointer to it; what
    qualifies the value itself is not part of a pointee and is left out."""
    a, b = _parts(old), _parts(new)
    if a is None or b is None or (a[0], a[2]) != (b[0], b[2]):
        return None

    def shape(group: str) -> str:
        return re.sub(r"\s+|const\b|volatile\b", "", group)

    if shape(a[1]) != shape(b[1]):
        return None
    return _levels(a[1]), _levels(b[1])
