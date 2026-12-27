# SPDX-License-Identifier: Apache-2.0
"""Whether a path in debug info is a header of the C or C++ implementation.

Debug info names the file that declares a type and has no list of the library's
own headers. ``/usr/include/mylib/api.h`` may be the library's, so a system
directory alone proves nothing. The compiler's include directory, the C++
standard library, the internal directories of the C library and the kernel, and
the C headers by their standard names belong to no other library.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

__all__ = ["is_toolchain_header"]

_COMPILER = re.compile(
    r"/lib(?:32|64|exec)?/(?:gcc/[^/]+/[\d.]+[^/]*/include(?:-fixed)?|clang/[\d.]+/include)/"
)
_INTERNAL = frozenset(
    {"asm", "asm-generic", "bits", "c++", "gnu", "linux", "machine", "sys"}
)
_STANDARD = frozenset(
    "assert complex ctype errno fenv float inttypes iso646 limits locale math "
    "pthread sched semaphore setjmp signal stdalign stdarg stdatomic stdbool "
    "stdckdint stddef stdint stdio stdlib stdnoreturn string strings tgmath "
    "threads time uchar unistd wchar wctype".split()
)
_TRIPLE = re.compile(r"[a-z\d_]+(?:-[a-z\d_]+)*-(?:linux|gnu|musl)[a-z\d_-]*")


def is_toolchain_header(path: str) -> bool:
    """Whether *path* is the compiler's, the C library's or the kernel's."""
    if _COMPILER.search(path):
        return True
    _, found, below = path.rpartition("/usr/include/")
    if not found:
        return False
    parts = PurePosixPath(below).parts
    if len(parts) > 1 and _TRIPLE.fullmatch(parts[0]):
        parts = parts[1:]
    if len(parts) > 1:
        return parts[0] in _INTERNAL
    name, dot, suffix = parts[0].rpartition(".") if parts else ("", "", "")
    return bool(dot) and suffix == "h" and name in _STANDARD
