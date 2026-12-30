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

"""Copying and pickling a frozen, slotted dataclass without re-reading its fields.

``dataclass(frozen=True, slots=True)`` gives a class a ``__getstate__`` and a
``__setstate__`` that call ``dataclasses.fields()`` for every *instance*. A
snapshot holds millions of facts and identities, and crossing the boundary
between a side's process and the comparison spent most of its time there.
:func:`bound_slot_state` replaces the pair with one bound to the class's own
slots. The state is the same list, so a pickle written either way reads
either way.
"""

from __future__ import annotations

from dataclasses import fields
from operator import attrgetter
from typing import Any, TypeVar

_C = TypeVar("_C", bound=type)


def bound_slot_state(cls: _C) -> _C:
    """Class decorator; apply above ``@dataclass(frozen=True, slots=True)``."""
    names = [f.name for f in fields(cls)]
    if len(names) < 2:
        raise TypeError(f"{cls.__name__}: needs at least two fields")
    read = attrgetter(*names)
    writers = [getattr(cls, name).__set__ for name in names]

    def getstate(self: Any) -> list[Any]:
        return list(read(self))

    def setstate(self: Any, state: list[Any]) -> None:
        for write, value in zip(writers, state):
            write(self, value)

    for name, method in (("__getstate__", getstate), ("__setstate__", setstate)):
        setattr(cls, name, method)
    return cls
