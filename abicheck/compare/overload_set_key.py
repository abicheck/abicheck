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

"""The overload set a function belongs to, keyed per class-template
specialization.

``diff_templates.detect_overload_set_rerouted`` used to group functions by a
stem with *every* template argument list removed, so ``C<int>::f`` and
``C<long>::f`` shared one set. When each specialization lost one overload and
gained another in opposite directions, the merged sets were equal and the
re-routing went unreported.

Overloads of one name live in one scope, and a class-template specialization
is its own scope. The key here therefore keeps the enclosing scopes' template
arguments and drops only the function's own: instantiations of one function
template (``f<int>``, ``f<long>``) stay one family, as before. The scope
arguments are written in :func:`~abicheck.model.specialization_spelling.
canonical_specialization_spelling`, so the demangler's ``C<long>`` and a
header backend's ``C<long int>`` give the same key.
"""

from __future__ import annotations

from ..model.execution_cache import memoized
from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)

__all__ = ["overload_set_key"]

_TRAILING_QUALIFIERS = ("const", "volatile", "&&", "&", "noexcept")


def _without_parameters(text: str) -> str:
    """*text* without its trailing parameter list and qualifiers."""
    text = text.strip()
    changed = True
    while changed:
        changed = False
        for qual in _TRAILING_QUALIFIERS:
            if text.endswith(qual) and not text.endswith("operator" + qual):
                text = text[: -len(qual)].rstrip()
                changed = True
    if not text.endswith(")") or text.endswith("operator()"):
        return text
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        if text[i] == ")":
            depth += 1
        elif text[i] == "(":
            depth -= 1
            if depth == 0:
                head = text[:i].rstrip()
                return head if head else text
    return text


def _without_own_arguments(component: str) -> str:
    """The function's own name without its template argument list."""
    if component.startswith("operator") or not component.endswith(">"):
        return component
    open_at = component.find("<")
    return component[:open_at] if open_at > 0 else component


@memoized(maxsize=1 << 16)
def overload_set_key(qname: str) -> str:
    """The overload-set key of the function spelled *qname* (a qualified
    name, optionally demangled with a leading return type and a parameter
    list)."""
    text = _without_parameters(canonical_specialization_spelling(qname))
    pieces = split_top_level(text, " ")
    # Only a function template's demangling leads with its return type; a
    # space in any other name ("non-virtual thunk to f") is not one.
    if len(pieces) > 1 and "<" in text and not pieces[-1].startswith("operator"):
        text = pieces[-1]
    components = split_top_level(text, "::")
    components[-1] = _without_own_arguments(components[-1])
    return "::".join(components)
