# SPDX-License-Identifier: Apache-2.0
"""The declarations a template-argument list names."""

from __future__ import annotations

import re

__all__ = ["argument_names"]

_NAME = re.compile(r"[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*")
#: Fundamental types and keywords, also run together: a comparison key that
#: drops the spaces spells ``unsigned long`` as one word.
_KEYWORDS = re.compile(
    r"(?:auto|bool|char(?:8_t|16_t|32_t)?|const|double|enum|false|float|int|long"
    r"|nullptr|short|signed|struct|true|unsigned|void|volatile|wchar_t|__int128)+"
)


def argument_names(arguments: str) -> list[tuple[str, ...]]:
    """The scope path of each name in *arguments*. One that reads as keywords is
    left out."""
    return [
        tuple(part.strip() for part in name.split("::"))
        for name in _NAME.findall(arguments)
        if _KEYWORDS.fullmatch(name) is None
    ]
