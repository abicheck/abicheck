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

"""How deep a class-template specialization nests one template in itself."""

from __future__ import annotations

import re
from collections import Counter

__all__ = ["nesting_depths", "self_nesting"]

#: A template name with its opening bracket, or one bracket. ``->``, a
#: comparison inside parentheses and a quoted literal open and close nothing.
_TOKEN = re.compile(
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|([\w:~]+)\s*<(?![<=])|->|[<>()]"
)


def nesting_depths(spelling: str) -> dict[str, int]:
    """How often each template of *spelling* occurs on a single nesting path.

    Told apart by unqualified name: one spelling can leave out the inline
    namespace the other writes (``v1::future<future<int>>``)."""
    path: list[str] = []
    open_: Counter[str] = Counter()
    deepest: dict[str, int] = {}
    for token in _TOKEN.finditer(spelling):
        text, name = token[0], token[1]
        if name or text == "(":
            path.append(name.rpartition(":")[2] if name else text)
            open_[path[-1]] += 1
            if name:
                deepest[path[-1]] = max(deepest.get(path[-1], 0), open_[path[-1]])
        elif text == ")":
            while path:
                closed = path.pop()
                open_[closed] -= 1
                if closed == "(":
                    break
        elif text == ">" and path and path[-1] != "(":
            open_[path.pop()] -= 1
    return deepest


def self_nesting(spelling: str) -> int:
    """The deepest of :func:`nesting_depths`, 0 without a template."""
    return max(nesting_depths(spelling).values(), default=0)
