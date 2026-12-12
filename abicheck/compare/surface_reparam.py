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

"""The new-side entity of a parameter-list change (ADR-096 coverage).

A C++ function whose parameters change gets a new mangled name. The
``func_params_changed`` finding is keyed by the *old* symbol and carries the
new parameter list as its ``new_value``; the added record and ELF symbol of
the new mangling are the same change seen from the new side. They match
only when the added symbol demangles to the finding's function name with
exactly the finding's new parameter list, so an unrelated overload added in
the same release stays unexplained.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from abicheck.compare.surface_delta import SurfaceDifference
from abicheck.compare.surface_names import NameKey, name_key, strip_return_type
from abicheck.demangle import demangle

_REPARAM_KINDS = frozenset({"func_params_changed"})

#: Sections whose entity label is a function's mangled symbol.
_SYMBOL_SECTIONS = frozenset({("declarations", "functions"), ("binary", "elf.symbols")})

Signature = tuple[NameKey, str]


def _params(text: str) -> str:
    """*text*'s parameter list with all whitespace dropped."""
    return "".join(text.split())


def _split(demangled: str) -> Signature | None:
    """``(declared name key, parameter list)`` of a demangled function."""
    declared = strip_return_type(demangled)
    depth, open_at = 0, -1
    for i, ch in enumerate(declared):
        if ch == "<":
            depth += 1
        elif ch == ">" and depth:
            depth -= 1
        elif ch == "(" and depth == 0 and i > 0:
            open_at = i
            break
    if open_at <= 0:
        return None
    key = name_key(declared[:open_at])
    # The list ends at its matching parenthesis; a cv- or ref-qualifier
    # after it is not part of the parameters.
    level, close_at = 0, len(declared)
    for j in range(open_at, len(declared)):
        level += {"(": 1, ")": -1}.get(declared[j], 0)
        if level == 0:
            close_at = j + 1
            break
    return (key, _params(declared[open_at:close_at])) if key else None


def reparam_signatures(changes: Iterable[Any]) -> frozenset[Signature]:
    """New-side signatures of every parameter-list change in *changes*."""
    out: set[Signature] = set()
    for c in changes:
        if str(getattr(c.kind, "value", c.kind)) not in _REPARAM_KINDS:
            continue
        symbol, new = str(c.symbol or ""), getattr(c, "new_value", None)
        text = demangle(symbol) if symbol.startswith("_Z") else None
        if not text or text == symbol or not isinstance(new, str):
            continue
        old = _split(text)
        if old is not None:
            out.add((old[0], _params(new)))
    return frozenset(out)


def is_reparam_successor(
    diff: SurfaceDifference, signatures: frozenset[Signature]
) -> bool:
    """*diff* adds the new mangling of a parameter-list change."""
    if not signatures or diff.field_path or diff.old is not None:
        return False
    if diff.entity[:2] not in _SYMBOL_SECTIONS or len(diff.entity) < 3:
        return False
    label = diff.entity[2]
    text = demangle(label) if label.startswith("_Z") else None
    if not text or text == label:
        return False
    return _split(text) in signatures


__all__ = ["is_reparam_successor", "reparam_signatures"]
