# SPDX-License-Identifier: Apache-2.0
"""The size and register class a C or C++ scalar's spelling has on Unix.

For a scalar no producer gave an ABI fact, such as an array's element.
"""

from __future__ import annotations

from .abi_fundamental import AbiFundamental, FundamentalEncoding

__all__ = ["lp64_scalar"]

_FLOATS = {"float": 4, "double": 8, "_Float32": 4, "_Float64": 8}
_QUALIFIERS = frozenset({"const", "volatile"})
_SIGNS = frozenset({"signed", "unsigned"})
_FIXED = {"char": 1, "char8_t": 1, "bool": 1, "_Bool": 1, "char16_t": 2, "char32_t": 4}
#: Names with an encoding of their own. A plain ``char`` reads as signed, the
#: x86-64 default; a caller that depends on it has to know the build's choice.
_ENCODINGS = {
    "bool": FundamentalEncoding.BOOLEAN,
    "_Bool": FundamentalEncoding.BOOLEAN,
    "char8_t": FundamentalEncoding.UNSIGNED,
    "char16_t": FundamentalEncoding.UNSIGNED,
    "char32_t": FundamentalEncoding.UNSIGNED,
}


def lp64_scalar(spelling: str, long_bytes: int = 8) -> AbiFundamental | None:
    """*spelling*'s ABI properties; ``None`` for anything else than a scalar
    whose size every LP64 Unix ABI agrees on (``long double`` is not one).
    ILP32 differs in *long_bytes* alone, which is 4 there."""
    words = sorted(word for word in spelling.split() if word not in _QUALIFIERS)
    if len(words) == 1 and words[0] in _FLOATS:
        size = _FLOATS[words[0]]
        return AbiFundamental(FundamentalEncoding.FLOAT, size, size)
    signs = [word for word in words if word in _SIGNS]
    rest = [word for word in words if word not in _SIGNS]
    if len(signs) > 1:
        return None
    if len(rest) == 1 and rest[0] in _FIXED and (rest[0] == "char" or not signs):
        size = _FIXED[rest[0]]
    elif rest in (["short"], ["int", "short"]):
        size = 2
    elif rest in ([], ["int"]) and (rest or signs):
        size = 4
    elif rest in (["long"], ["int", "long"]):
        size = long_bytes
    elif rest in (["long", "long"], ["int", "long", "long"]):
        size = 8
    else:
        return None
    unsigned = "unsigned" in signs
    encoding = FundamentalEncoding.UNSIGNED if unsigned else FundamentalEncoding.SIGNED
    if len(rest) == 1:
        encoding = _ENCODINGS.get(rest[0], encoding)
    return AbiFundamental(encoding, size, size)
