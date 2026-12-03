# SPDX-License-Identifier: Apache-2.0
"""Exception specifications on a direct pointer to a function."""

from __future__ import annotations

import re

# Match the pointed-to function's own suffix. Nested declarators and
# nonliteral expressions require separate compiler evidence.
_DIRECT_CALLBACK = re.compile(
    r"(?P<result>[^()]+)\(\s*\*\s*(?:(?:const|volatile)\b\s*)*\)(?P<args>\([^()]*\))"
    r"(?:\s+(?P<spec>noexcept(?:\(\s*(?P<literal>true|false|0|1)\s*\))?))?"
)


def direct_callback_exception_spec(spelling: str) -> tuple[str, bool] | None:
    match = _DIRECT_CALLBACK.fullmatch(spelling)
    if match is None:
        return None
    nonthrowing = bool(match["spec"]) and match["literal"] not in ("false", "0")
    return f"{match['result'].rstrip()} (*){match['args']}", nonthrowing
