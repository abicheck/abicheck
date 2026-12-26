# SPDX-License-Identifier: Apache-2.0
"""The command line a ``DW_AT_producer`` string records, as arguments."""

from __future__ import annotations

import re

__all__ = ["producer_words"]

_WORD = re.compile(r"(?:\\.|\S)+", re.S)


def producer_words(producer: str) -> list[str]:
    """*producer* split into words, each argument whole.

    Clang writes a space or a backslash inside an argument behind a backslash:
    ``-D NOTE=hi\\ -mavx`` defines one macro and enables nothing. GCC copies its
    arguments as they are, so a backslash there is only a character.
    """
    if "\\" not in producer or producer.lstrip().startswith("GNU "):
        return producer.split()
    return _WORD.findall(producer)
