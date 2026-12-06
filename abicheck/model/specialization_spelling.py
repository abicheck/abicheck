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

"""One spelling for a class-template specialization's name, whichever tool
wrote it.

The same specialization reaches abicheck spelled several ways: the GNU
demangler writes ``C<long>``, castxml and clang write ``C<long int>``,
whitespace around ``*``/``&``/``,`` and before a closing ``>`` varies, and
signedness keywords come in either order (``long unsigned int``,
``unsigned long``). A key built from one spelling never meets the other.

:func:`canonical_specialization_spelling` rewrites a name into one canonical
form: single spaces only where two identifiers meet, and each builtin
integer type in its shortest standard spelling with ``unsigned`` first.
It never resolves aliases, never adds or removes template arguments, and
never touches a namespace, so two names it equates differ only in spelling.
"""

from __future__ import annotations

import re

__all__ = [
    "canonical_specialization_spelling",
    "split_top_level",
]

_TOKEN = re.compile(r"[A-Za-z_]\w*|\d+\w*|::|<<=?|>>=?|->|\S")

#: Builtin integer keyword multisets and their canonical spelling.
_INTEGER_KEYWORDS = frozenset({"signed", "unsigned", "short", "int", "long", "char"})


def _canonical_integer(words: list[str]) -> str:
    """The canonical spelling of one run of integer keywords."""
    counts = {w: words.count(w) for w in set(words)}
    longs = counts.get("long", 0)
    if "char" in counts:
        sign = [w for w in ("signed", "unsigned") if w in counts]
        return " ".join([*sign, "char"])
    unsigned = "unsigned" in counts
    if "short" in counts:
        base = "short"
    elif longs:
        base = " ".join(["long"] * longs)
    else:
        base = "int"
    return f"unsigned {base}" if unsigned else base


def canonical_specialization_spelling(name: str) -> str:
    """*name* rewritten in the canonical spelling described in the module
    docstring. Idempotent: ``f(f(x)) == f(x)``."""
    tokens = _TOKEN.findall(name)
    out: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if run:
            out.append(_canonical_integer(run))
            run.clear()

    for tok in tokens:
        if tok in _INTEGER_KEYWORDS:
            run.append(tok)
            continue
        flush()
        out.append(tok)
    flush()
    parts: list[str] = []
    for tok in out:
        if (
            parts
            and (parts[-1][-1].isalnum() or parts[-1][-1] == "_")
            and (tok[0].isalnum() or tok[0] == "_")
        ):
            parts.append(" ")
        parts.append(tok)
    return "".join(parts)


def split_top_level(text: str, sep: str) -> list[str]:
    """*text* split on *sep* outside every ``<>``/``()``/``[]`` nesting."""
    parts: list[str] = []
    depth = 0
    start = 0
    i = 0
    while i < len(text):
        c = text[i]
        if c in "<([":
            depth += 1
        elif c in ">)]":
            depth = max(depth - 1, 0)
        elif depth == 0 and text.startswith(sep, i):
            parts.append(text[start:i])
            i += len(sep)
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return parts
