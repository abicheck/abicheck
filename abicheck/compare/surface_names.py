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

NameKey = tuple[str, ...]

_TIGHT = frozenset("<>,*&()[]:")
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
    return "".join(out)


def _is_operator_at(name: str, i: int) -> bool:
    """``operator`` starts a complete keyword at *i*, not ``operators``."""
    if name[i : i + len(_OPERATOR)] != _OPERATOR:
        return False
    nxt = name[i + len(_OPERATOR) : i + len(_OPERATOR) + 1]
    return not (nxt.isalnum() or nxt == "_")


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
            end = name.find("(", i + len(_OPERATOR) + 1)
            current.append(name[i : end if end >= 0 else n])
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
