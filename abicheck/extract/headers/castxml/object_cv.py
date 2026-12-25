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

"""The qualification of a declared object: a member or a variable.

An array is qualified as its elements are ([basic.type.qualifier]/5, C17
6.7.3p10), so ``const int m[2]`` cannot be assigned any more than ``const int
m``. CastXML puts the qualifier on the element type. A parameter is another
matter: there an array is a pointer, and the element's qualifier the pointee's.
"""

from __future__ import annotations

from .context import CastxmlParserContext
from .type_resolution import resolve_cv_restrict

__all__ = ["object_cv"]

_TRANSPARENT = ("CvQualifiedType", "Typedef", "ElaboratedType")
_MAX_DEPTH = 40


def _element_type(ctx: CastxmlParserContext, id_: str) -> str | None:
    """The element type's id when *id_* names an array, else ``None``."""
    for _ in range(_MAX_DEPTH):
        el = ctx.resolve(id_)
        if el is None:
            return None
        id_ = el.get("type", "")
        if el.tag == "ArrayType":
            return id_
        if el.tag not in _TRANSPARENT:
            return None
    return None


def object_cv(ctx: CastxmlParserContext, id_: str) -> tuple[bool, bool]:
    """``(const, volatile)`` of an object declared with the type *id_*."""
    const = volatile = False
    current: str | None = id_
    for _ in range(_MAX_DEPTH):
        if not current:
            break
        own_const, own_volatile, _ = resolve_cv_restrict(ctx, current)
        const, volatile = const or own_const, volatile or own_volatile
        current = _element_type(ctx, current)
    return const, volatile
