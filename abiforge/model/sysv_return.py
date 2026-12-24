# SPDX-License-Identifier: Apache-2.0
"""How x86-64 System V returns a record, from its flattened members.

Psabi 3.2.3: a record above two eightbytes, or with a member off its natural
alignment, travels in memory. Otherwise each eightbyte has a class. What this
small classifier does not model gives ``None``, never a guess.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal, NamedTuple

Kind = Literal["INTEGER", "SSE", "X87"]


class Scalar(NamedTuple):
    """One scalar inside a record. ``align`` is 0 for a bit-field."""

    offset: int
    size: int
    align: int
    kind: Kind


def returned_in(size: int, members: Iterable[Scalar]) -> str | None:
    """``memory`` or the register classes, for a trivially copyable record."""
    if size > 128:
        return "memory"
    scalars = list(members)
    if any(m.align and m.offset % m.align for m in scalars):
        return "memory"
    if any(m.kind == "X87" for m in scalars):
        return "registers:X87" if len(scalars) == 1 else None
    if not scalars or any(m.size <= 0 for m in scalars):
        return None
    words: dict[int, set[Kind]] = {}
    for member in scalars:
        for word in range(
            member.offset // 64, (member.offset + member.size - 1) // 64 + 1
        ):
            words.setdefault(word, set()).add(member.kind)
    if set(words) != set(range((size + 63) // 64)):
        return None  # an eightbyte of padding only
    return "registers:" + ",".join(
        "INTEGER" if "INTEGER" in words[word] else "SSE" for word in sorted(words)
    )
