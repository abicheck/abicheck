# SPDX-License-Identifier: Apache-2.0
"""Headers that refuse every inclusion, known from their text.

A header kept for documentation can open with ``static_assert(false, "Do not
include!");``. Named by ``-H include/``, it fails the parse of the whole
directory. CastXML and the header graph's clang each parsed all headers to
learn that, dropped the header the error named, and parsed the rest: on SVS
8 s of CastXML and 18 s of clang for each side.

Only a file whose first token is such an assertion counts: nothing before it in
the file can guard it. A listed header that defines ``static_assert`` or ``false`` as a
macro leaves the answer to the parse. Every other refusal
(``#error`` under a condition, an assertion on a macro) is left to the parse.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from ..errors import SnapshotError

#: A file that may give the word another meaning, or whose lines a trigraph joins.
#: A comment after ``define`` is not read: it may hide either word.
_UNSURE = re.compile(
    r"define(?:/\*|\s+(?:/\*|(?:static_assert|_Static_assert|false)\b))|\?\?/"
)
_SPLICE = re.compile(r"\\[ \t\f\v\r]*\n")

__all__ = ["raise_if_refused", "refusal"]

_FIRST_TOKEN = re.compile(
    # A backslash joins the next line to a comment, blanks after it or not.
    r"\ufeff?(?>\s+|//(?:\\[ \t\f\v\r]*\n|[^\n])*+|/\*.*?\*/"
    r"|\#[ \t]*pragma[ \t]+once[ \t\r]*(?=\n|/[/*]))*+"
    r"(static_assert|_Static_assert)\s*\(\s*(?:false|0)\s*[,)]",
    re.DOTALL,
)


def refusal(headers: Iterable[Path]) -> SnapshotError | None:
    """The error a parse of *headers* ends with, where some refuse inclusion.

    It carries one diagnostic for each such header, in the compiler's format,
    so a caller attributes it as it does a real one. ``None`` where no header,
    or every header, refuses: the parse then says it better.
    """
    lines: list[str] = []
    count = 0
    for header in headers:
        count += 1
        try:
            text = header.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _UNSURE.search(_SPLICE.sub("", text)):
            return None
        if found := _FIRST_TOKEN.match(text):
            line = text.count("\n", 0, found.start(1)) + 1
            lines.append(f"{header}:{line}:1: error: static assertion failed")
    if not lines or len(lines) == count:
        return None
    error = SnapshotError(
        f"{len(lines)} of {count} header(s) refuse inclusion with a failing "
        "static_assert"
    )
    error.stderr = "\n".join(lines)
    return error


def raise_if_refused(headers: Iterable[Path]) -> None:
    """Raise :func:`refusal`'s error, if there is one."""
    if (error := refusal(headers)) is not None:
        raise error
