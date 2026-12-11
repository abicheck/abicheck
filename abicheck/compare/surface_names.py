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

"""Scope-aware name keys for matching findings to surface differences.

ADR-096's coverage rules match a difference to the findings that name its
entity. Findings spell names inconsistently: fully qualified
(``mylib::descriptor<float, mylib::dist<float> >::dimension``), relative to
an enclosing entity (``Color::BLUE``) or bare (``descriptor<mylib::m::a>``).
A *name key* is the tuple of top-level scope components with template
arguments kept and spacing normalized, so those spellings compare
structurally.

Two keys match when the finding's key is a suffix of the entity's key: a
finding gives at most the scope it knows. ``descriptor<m::a>`` therefore
names ``mylib::descriptor<m::a>``, while ``a::Widget`` never names
``b::Widget`` and ``descriptor<m::a>`` never names ``descriptor<m::b>``.
"""

from __future__ import annotations

from collections.abc import Iterable

from abicheck.model.integer_literal_spelling import without_integer_literal_suffixes

NameKey = tuple[str, ...]

_TIGHT = frozenset("<>,*&()[]:")
#: An integer literal's type suffix (``1ul``): a demangler spells a
#: non-type template argument with it, a declaration spells it bare.
_OPERATOR = "operator"


def _normalize(component: str) -> str:
    """Collapse whitespace, dropping it next to punctuation (``> >`` → ``>>``)."""
    text = " ".join(component.split())
    out: list[str] = []
    for i, ch in enumerate(text):
        if ch == " ":
            prev = out[-1] if out else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if prev in _TIGHT or nxt in _TIGHT:
                continue
        out.append(ch)
    return without_integer_literal_suffixes("".join(out))


def _is_operator_at(name: str, i: int) -> bool:
    """``operator`` starts a complete keyword at *i*, not ``operators``."""
    if name[i : i + len(_OPERATOR)] != _OPERATOR:
        return False
    nxt = name[i + len(_OPERATOR) : i + len(_OPERATOR) + 1]
    return not (nxt.isalnum() or nxt == "_")


def _top_level_groups(text: str, start: int) -> list[tuple[int, int]]:
    """``(start, end)`` of each top-level parenthesized group from *start*."""
    groups: list[tuple[int, int]] = []
    depth = 0
    open_at = -1
    for j in range(start, len(text)):
        ch = text[j]
        if ch == "(":
            if depth == 0:
                open_at = j
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
            if depth == 0:
                groups.append((open_at, j + 1))
    return groups


def _operator_name(text: str) -> str:
    """An ``operator`` component without its own parameter list.

    The operator's parameter list is the last top-level group; earlier
    groups belong to the name (``operator()``) or to a conversion target
    (``operator void (*)(int)``), so two conversions to different
    function-pointer types stay distinct.
    """
    first = len(_OPERATOR)
    rest = text[first:].lstrip()
    if rest[:2] == "()":
        first = len(text) - len(rest) + 2
    groups = _top_level_groups(text, first)
    if not groups:
        return text
    return text[: groups[-1][0]]


def strip_return_type(text: str) -> str:
    """*text* without a leading return type (``void ns::f<int>(int)``).

    The Itanium mangling encodes a template function's return type, so its
    demangled spelling opens with it. The declared name starts after the
    last top-level space before the parameter list, unless that space
    belongs to an ``operator`` spelling (``operator new``, ``operator int``).
    """
    depth = 0
    cut = -1
    for j, ch in enumerate(text):
        if ch in "<(":
            head = text[:j].rstrip()
            if (
                ch == "("
                and depth == 0
                and head[max(0, len(head) - len(_OPERATOR)) :] != _OPERATOR
            ):
                break
            depth += 1
        elif ch in ">)" and depth:
            depth -= 1
        elif ch == " " and depth == 0:
            at = j - len(_OPERATOR)
            before = text[at - 1 : at] if at > 0 else ""
            if (
                at >= 0
                and text[at:j] == _OPERATOR
                and not (before.isalnum() or before == "_")
            ):
                break
            cut = j
    return text[cut + 1 :] if cut >= 0 else text


def name_key(name: str) -> NameKey:
    """Top-level ``::`` components of *name*, template arguments kept.

    A trailing parameter list is dropped; a component that opens with a
    parenthesis (``(anonymous namespace)``) is kept whole. An ``operator``
    component is taken whole to the parameter list, because its spelling (``operator<<``)
    contains the bracket characters the depth count relies on.
    """
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    i = 0
    n = len(name)
    while i < n:
        ch = name[i]
        if depth == 0 and not current and _is_operator_at(name, i):
            current.append(_operator_name(name[i:]))
            break
        if depth == 0 and ch == "(":
            if current:
                break  # the parameter list
            # ``(anonymous namespace)``: a parenthesized component
            close = name.find(")", i)
            current.append(name[i : close + 1 if close >= 0 else n])
            i = close + 1 if close >= 0 else n
            continue
        if ch == "<":
            depth += 1
        elif ch == ">" and depth:
            depth -= 1
        if depth == 0 and name[i : i + 2] == "::":
            parts.append("".join(current))
            current = []
            i += 2
            continue
        current.append(ch)
        i += 1
    parts.append("".join(current))
    return tuple(p for p in (_normalize(c) for c in parts) if p)


def key_matches(entity: NameKey, findings: frozenset[NameKey]) -> bool:
    """True when some suffix of *entity* is a finding's key."""
    return any(entity[i:] in findings for i in range(len(entity)))


def keys_of(names: Iterable[str]) -> frozenset[NameKey]:
    return frozenset(k for k in (name_key(n) for n in names) if k)


__all__ = ["NameKey", "key_matches", "keys_of", "name_key"]
