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

"""Bind a call to its parameters without :class:`inspect.Signature`.

``Signature.bind`` costs ~10 us, more than most memoized bodies' own cache hit.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping, Sequence
from typing import Any

__all__ = ["name_binder"]

_NO_DEFAULT: Any = object()


def name_binder(
    params: Sequence[inspect.Parameter],
) -> Callable[[tuple[Any, ...], Mapping[str, Any]], tuple[Any, ...] | None]:
    """A function giving a call's argument values in signature order, defaults
    filled in, for a signature without ``*args`` and ``**kwargs``.

    It answers ``None`` for a call it cannot bind (a missing, unknown or
    repeated argument), which ``Signature.bind`` then rejects with the
    ``TypeError`` the call would raise.
    """
    positional = sum(p.kind is not p.KEYWORD_ONLY for p in params)
    # ``""`` names a positional-only parameter; no keyword can fill it.
    slots = tuple(
        (
            "" if p.kind is p.POSITIONAL_ONLY else p.name,
            _NO_DEFAULT if p.default is p.empty else p.default,
        )
        for p in params
    )

    def bind(
        args: tuple[Any, ...], kwargs: Mapping[str, Any]
    ) -> tuple[Any, ...] | None:
        if len(args) > positional:
            return None
        values = list(args)
        used = 0
        for name, default in slots[len(args) :]:
            if name and name in kwargs:
                values.append(kwargs[name])
                used += 1
            elif default is not _NO_DEFAULT:
                values.append(default)
            else:
                return None
        return tuple(values) if used == len(kwargs) else None

    return bind
