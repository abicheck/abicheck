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

"""Whether a header set needs a C++ parse, read from the header text."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Sequence
from pathlib import Path

from ...model.execution_cache import memoized
from .ast_config import MODULE_INTERFACE_SUFFIXES

__all__ = ["_CPP_ONLY_PATTERNS", "_CPP_PATTERNS", "_detect_cpp_headers"]

# C++ file extensions that unambiguously indicate C++ content.
_CPP_EXTENSIONS = (
    frozenset({".hpp", ".hxx", ".hh", ".h++", ".tpp"}) | MODULE_INTERFACE_SUFFIXES
)

# ``extern "C"`` is special: it appears in *valid C* headers (guarded by
# ``#ifdef __cplusplus``), so its presence means "castxml parses in C++ mode" but
# does NOT mean the header *requires* C++. It is kept out of _CPP_ONLY_PATTERNS so
# the C→C++ retry (G16/A3) is never triggered by it — a guarded ``extern "C"``
# header that fails in C mode failed for a real reason, and retrying as C++ would
# skip the ``#ifndef __cplusplus`` branches and mask that error (Codex review).
_EXTERN_C_PATTERN = re.compile(rb'^(?!\s*#).*?\bextern\s+"C"')

# Genuinely C++-only constructs: a *valid C* header cannot contain these, so they
# are a reliable signal that ``--lang c`` was mis-specified and a C++ retry is the
# right degrade. Match actual declarations, not keywords in comments (applied
# line-by-line to non-comment lines).
_CPP_ONLY_PATTERNS = (
    re.compile(rb"^\s*class\s+\w+\s*[:{]"),  # class Foo { / class Foo :
    re.compile(rb"^\s*namespace\s+\w+"),  # namespace ns
    re.compile(rb"^\s*template\s*<"),  # template<...>
    re.compile(rb"^\s*using\s+\w+\s*="),  # using alias = ...
    re.compile(rb"^\s*public\s*:"),  # public:
    re.compile(rb"^\s*private\s*:"),  # private:
    re.compile(rb"^\s*protected\s*:"),  # protected:
    # C++ keywords that can appear anywhere in a line (not just at start)
    re.compile(rb"\bvirtual\s+"),  # virtual member functions
    re.compile(rb"(?<!\w)~\w+\s*\("),  # destructor ~Foo()
    re.compile(rb":\s*public\s+\w+"),  # struct Derived : public Base
    re.compile(rb":\s*private\s+\w+"),  # : private Base
    re.compile(rb":\s*protected\s+\w+"),  # : protected Base
    re.compile(rb"\bclass\s+\w+\s*[{;]"),  # class anywhere (forward decl or def)
    re.compile(rb"\bconst\s+\w[\w:]*\s*&"),  # const Type& reference (C++ idiom)
    re.compile(rb"\bstatic_cast\b"),  # C++ cast
    re.compile(rb"\bconstexpr\b"),  # C++ constexpr
    re.compile(rb"\bnullptr\b"),  # C++ nullptr
    re.compile(rb"\bnoexcept\b"),  # C++ noexcept
    # Consume qualifiers once. A run of ampersands has no competing tokenizations.
    re.compile(
        rb"\)\s*+(?:(?:const|volatile)\b\s*+|&\s*+)*+(?:->[^;{}=]*?)?"
        rb"\b(?:override|final)\b(?=\s*(?:[;{=\[]|override\b|final\b))"
    ),  # member virt-specifier
    re.compile(rb"\b(?:class|struct|union)\s+\w+\s+final\s*[:{]"),
    # C++17 inline *variable* (``inline int x = 1;``, ``static inline const T
    # y;``). C99/C11 allow ``inline`` only on functions, so a valid C header
    # never declares one; the declaration has no parenthesis (a function
    # declarator would), and ends in an initializer, a semicolon or an array
    # bound. Without this a header whose only C++ signal is such a variable
    # was auto-detected as C, and both frontends rejected it.
    re.compile(
        rb"^\s*(?:(?:static|extern)\s+)?inline\s+(?!.*\()[^;{}]*?\b\w+\s*(?:=|;|\[)"
    ),
)

# Full set used for auto language-mode detection (lang unspecified) and the
# failure hint: here ``extern "C"`` *does* count, because castxml always parses in
# a C++-ish mode, so an aggregate including an extern "C" header is built as .hpp.
# Both sets are tuples: they are read-only, and one of them is a default argument.
_CPP_PATTERNS = (_EXTERN_C_PATTERN, *_CPP_ONLY_PATTERNS)


def _content_witness(
    path: str, _patterns: tuple[re.Pattern[bytes], ...]
) -> bytes | None:
    try:
        return hashlib.blake2b(Path(path).read_bytes(), digest_size=16).digest()
    except OSError:
        return None


@memoized(maxsize=8192, witness=_content_witness)
def _has_cpp_line(path: str, patterns: tuple[re.Pattern[bytes], ...]) -> bool:
    """Whether a non-comment line of *path* matches one of *patterns*.

    Remembered per file content: an unparseable-header search asks about the
    same headers once per group it parses."""
    try:
        content = Path(path).read_bytes()
    except OSError:
        return False
    # Strip C-style block comments to reduce false positives
    content = re.sub(rb"/\*.*?\*/", b"", content, flags=re.DOTALL)
    for line in content.split(b"\n"):
        # Skip C++ line comments
        stripped = line.split(b"//")[0]
        if any(pat.search(stripped) for pat in patterns):
            return True
    return False


def _detect_cpp_headers(
    header_paths: Sequence[Path],
    patterns: Sequence[re.Pattern[bytes]] = _CPP_PATTERNS,
) -> bool:
    """Auto-detect whether headers require C++ compilation mode (FIX-A).

    Returns True if any header has a C++ extension or contains structural
    C++ syntax (class/namespace/template declarations on non-comment lines).

    With the default *patterns* (``_CPP_PATTERNS``) ``extern "C"`` counts as a
    C++ indicator, because castxml always parses in a C++-ish mode and the
    aggregate header must then be built as ``.hpp``. Pass ``_CPP_ONLY_PATTERNS``
    to require a *genuinely C++-only* construct (excluding ``extern "C"``) — used
    by the C→C++ retry so a valid C header is never re-parsed as C++ and have its
    real C-mode error masked (Codex review).
    """
    for p in header_paths:
        if p.suffix.lower() in _CPP_EXTENSIONS:
            return True
        if _has_cpp_line(os.fspath(p), tuple(patterns)):
            return True
    return False
