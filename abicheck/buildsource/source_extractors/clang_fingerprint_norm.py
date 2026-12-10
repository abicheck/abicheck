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

"""Normalizations a clang body fingerprint applies before hashing.

Both keep a fingerprint from moving on an edit that leaves the entity alone:
closure locations become ordinals, and a template is hashed without the
instantiations clang nests inside it.
"""

from __future__ import annotations

import re
from typing import Any

#: A closure or unnamed type as :func:`checkout_stable_spelling` leaves it:
#: ``(lambda:lib.h:4:37)``, ``(unnamed struct:lib.h:3:1)``, ``(anonymous union:...)``.
_CLOSURE_AT = re.compile(
    r"\((lambda|unnamed(?: [a-z]+)?|anonymous [a-z]+):([^\s():\"]+):(\d+):(\d+)\)"
)


def _closure_ordinals(text: str) -> str:
    """*text* with each closure/unnamed-type location replaced by its ordinal.

    A body fingerprint must not move when an unrelated declaration shifts the
    lines above it (an added record read as ``inline_body_changed``,
    2026-12-05). A closure's ABI identity is its order within the enclosing
    entity (Itanium ``Ul..E_<n>``), not its line, so the n-th distinct closure
    spelled in the body hashes as ``#n``: two lambdas in one body stay distinct,
    and reordering them is still a change.
    """
    seen: dict[tuple[str, str, str, str], int] = {}

    def ordinal(m: re.Match[str]) -> str:
        n = seen.setdefault((m[1], m[2], m[3], m[4]), len(seen))
        return f"({m[1]}:{m[2]}#{n})"

    return _CLOSURE_AT.sub(ordinal, text)


def template_pattern(node: dict[str, Any]) -> dict[str, Any]:
    """*node* without the specializations clang lists inside a template.

    clang nests every instantiation (``template long f<long>(long);``) and
    specialization under the ``*TemplateDecl`` after its parameters and the
    templated pattern. They are separate entities the binary tier reports;
    hashing them into the template's body made an added explicit
    instantiation read as ``template_body_changed`` (2026-12-05). The first
    declaration that is not a template parameter is the pattern; later ones
    are dropped, and non-declaration children (a requires-clause) are kept.
    """
    inner = node.get("inner")
    if not isinstance(inner, list):
        return node
    kept: list[Any] = []
    seen_pattern = False
    for child in inner:
        kind = str(child.get("kind", "")) if isinstance(child, dict) else ""
        if kind.endswith("Decl") and not kind.endswith("ParmDecl"):
            if seen_pattern:
                continue
            seen_pattern = True
        kept.append(child)
    return {**node, "inner": kept}
