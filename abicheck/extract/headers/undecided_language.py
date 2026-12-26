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

"""The language to read headers in when nothing about them decides it.

``extract.headers.toolchain._resolve_force_cpp`` reads such headers as C. A
comparison whose other side is C++ reads them as C++ inside
:func:`undecided_headers_are_cxx`, so both releases are read in one language.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

__all__ = ["undecided_header_is_cxx", "undecided_headers_are_cxx"]

_UNDECIDED_IS_CXX: ContextVar[bool] = ContextVar(
    "abicheck_undecided_header_is_cxx", default=False
)


def undecided_header_is_cxx() -> bool:
    """Whether headers with no sign of either language are read as C++."""
    return _UNDECIDED_IS_CXX.get()


@contextmanager
def undecided_headers_are_cxx() -> Iterator[None]:
    """Read headers with no sign of either language as C++ in this context."""
    token = _UNDECIDED_IS_CXX.set(True)
    try:
        yield
    finally:
        _UNDECIDED_IS_CXX.reset(token)
