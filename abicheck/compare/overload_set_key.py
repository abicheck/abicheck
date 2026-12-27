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

import re

from ..model import Function
from ..model.execution_cache import memoized
from ..model.specialization_spelling import (
    canonical_specialization_spelling,
    split_top_level,
)
from ..model.synthetic_key import synthetic_ctor_owner

__all__ = ["function_overload_set_key", "overload_set_key"]

_TRAILING_QUALIFIERS = ("const", "volatile", "&&", "&", "noexcept")


# What a trailing qualifier may follow: the parameter list, another
# qualifier, or whitespace -- never an identifier (``get_const``).
_AFTER_PARAMETERS = re.compile(r"(?:\)|&|\bconst|\bvolatile|\s)$")


def _without_parameters(text: str) -> str:
    """*text* without its trailing parameter list and qualifiers."""
    text = text.strip()
    changed = True
    while changed:
        changed = False
        for qual in _TRAILING_QUALIFIERS:
            if not text.endswith(qual) or text.endswith("operator" + qual):
                continue
            head = text[: -len(qual)]
            # a qualifier follows the parameter list, never an identifier
            # (``get_const``, ``C::make_const``)
            if _AFTER_PARAMETERS.search(head):
                text = head.rstrip()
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


_OPERATOR = re.compile(r"(?:^|::)operator(?!\w)")


def _declarator(text: str) -> str:
    """The function's own declarator: a pointer/reference-returning
    function's (``void (*ns::f(double))()``) is the parenthesized one."""
    text = _without_parameters(text)
    for _ in range(8):
        if not text.endswith(")"):
            break
        at = max(text.rfind("(*"), text.rfind("(&"))
        if at == -1:
            break
        inner = text[at + 2 : -1].lstrip("&").strip()
        text = _without_parameters(inner)
    return text


def _operator_without_arguments(component: str) -> str:
    """An operator template's name without its argument list
    (``operator()<int>`` -> ``operator()``, ``operator<<int>`` ->
    ``operator<``); a conversion target (``operator Box<int>``) and an
    operator token ending in ``>`` (``operator->``, ``operator<=>``) stay."""
    at = component.find("operator")
    rest = component[at + len("operator") :]
    if rest.startswith(" ") or not rest.endswith(">"):
        return component
    depth = 0
    for i in range(len(rest) - 1, -1, -1):
        if rest[i] == ">":
            depth += 1
        elif rest[i] == "<":
            depth -= 1
            if depth == 0:
                return component[: at + len("operator") + i] if i > 0 else component
    return component


def _without_own_arguments(component: str) -> str:
    """The function's own name without its template argument list."""
    if _OPERATOR.search(component):
        return _operator_without_arguments(component)
    if not component.endswith(">"):
        return component
    open_at = component.find("<")
    return component[:open_at] if open_at > 0 else component


@memoized(maxsize=1 << 16)
def overload_set_key(qname: str) -> str:
    """The overload-set key of the function spelled *qname* (a qualified
    name, optionally demangled with a leading return type and a parameter
    list)."""
    # the declarator is found before canonicalizing, which joins ``int* f``
    # into one piece
    text = _declarator(qname)
    pieces = split_top_level(text, " ")
    # An operator name may itself contain spaces (``C<int>::operator int``):
    # the declarator starts at the piece naming it.
    at = next((k for k, p in enumerate(pieces) if _OPERATOR.search(p)), None)
    if at is not None:
        text = " ".join(pieces[at:])
    # Only a function template's demangling leads with its return type; a
    # space in any other name ("non-virtual thunk to f") is not one.
    elif len(pieces) > 1 and "<" in text:
        text = pieces[-1]
    text = canonical_specialization_spelling(text)
    components = split_top_level(text, "::")
    components[-1] = _without_own_arguments(components[-1])
    return "::".join(components)


def function_overload_set_key(func: Function, qualified: str) -> str:
    """The overload-set key of *func*, whose resolved name is *qualified*.

    CastXML spells a constructor without its class, which its synthesized key
    names; ``Box<int>`` and ``Box<long>`` have separate constructor sets. A
    member of a class template's pattern has no symbol: its scope is its
    identity's, or the members of unrelated templates would be one set."""
    if "::" not in qualified:
        entity = func.entity_id
        if owner := synthetic_ctor_owner(func.mangled):
            qualified = f"{owner}::{qualified}"
        elif entity is not None and func.mangled == func.name:
            scope = [getattr(part, "name", None) for part in entity.scope]
            qualified = "::".join([*filter(None, scope), qualified])
    return overload_set_key(qualified)
