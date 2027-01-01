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
    "specialized_template",
    "canonical_specialization_spelling",
    "specializations_in",
    "split_top_level",
]

# A quoted literal is one token, kept verbatim (``C<"a b">``).
_TOKEN = re.compile(
    r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"
    r"|[A-Za-z_]\w*|\d+\w*|::|<<=?|>>=?|->|\S"
)

_QUALIFIER = re.compile(r"\b(?:\w+::)+")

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
    out: list[str] = []
    run: list[str] = []
    for tok in [*_TOKEN.findall(name), ""]:
        if tok in _INTEGER_KEYWORDS:
            run.append(tok)
            continue
        if run:
            out.append(_canonical_integer(run))
            run = []
        if tok:
            out.append(tok)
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


#: What can change the nesting of a name, and the quotes that hide it.
_NESTING = re.compile(r"[\"'<>()\[\]]")


def _literal_end(text: str, i: int) -> int:
    """Index just past the quoted literal opening at ``text[i]`` (the end of
    *text* when it is unterminated)."""
    quote = text[i]
    j = i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
            continue
        if text[j] == quote:
            return j + 1
        j += 1
    return len(text)


def split_top_level(text: str, sep: str) -> list[str]:
    """*text* split on *sep* outside every ``<>``/``()``/``[]`` nesting
    and every quoted literal."""
    if sep not in text:
        return [text]
    parts: list[str] = []
    depth = 0
    start = 0  # of the part being read
    i = 0
    while i < len(text):
        mark = _NESTING.search(text, i)
        end = mark.start() if mark is not None else len(text)
        if depth == 0:
            while (at := text.find(sep, i, end)) != -1:
                parts.append(text[start:at])
                start = i = at + len(sep)
        if mark is None:
            break
        c = text[end]
        if c in "\"'":
            i = _literal_end(text, end)
            continue
        depth = depth + 1 if c in "<([" else max(depth - 1, 0)
        i = end + 1
    parts.append(text[start:])
    return parts


def specialized_template(name: str) -> str | None:
    """The template *name* specializes, in canonical spelling, when *name*
    is itself a specialization (``ns::Box<int, Hold<int> >`` ->
    ``ns::Box``); ``None`` otherwise (``ns::Box<int>::Inner``, ``ns::Box``)."""
    canonical = canonical_specialization_spelling(name)
    if not canonical.endswith(">"):
        return None
    depth = 0
    for i in range(len(canonical) - 1, -1, -1):
        if canonical[i] == ">":
            depth += 1
        elif canonical[i] == "<":
            depth -= 1
            if depth == 0:
                return canonical[:i] or None
    return None


def specializations_in(scope: str) -> frozenset[str]:
    """The class-template specializations the qualified name *scope* consists
    of, in canonical spelling and without the namespaces of their arguments: a
    demangled name writes the inline ones."""
    spelled = canonical_specialization_spelling(scope)
    return frozenset(
        _QUALIFIER.sub("", part)
        for part in split_top_level(spelled, "::")
        if part.endswith(">")
    )
