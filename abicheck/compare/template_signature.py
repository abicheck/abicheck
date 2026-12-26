# SPDX-License-Identifier: Apache-2.0
"""The callable signatures a function template's source-name row records."""

from __future__ import annotations

import json
import operator
from collections.abc import Callable

__all__ = ["TemplateSignature", "accepts_every_call", "decode_signatures"]

#: ``(return type, parameters, qualifiers)``; a parameter with a default
#: argument ends in ``=``.
TemplateSignature = tuple[str, tuple[str, ...], str]


def decode_signatures(value: str) -> list[TemplateSignature]:
    return [(str(r), tuple(map(str, p)), str(q)) for r, p, q in json.loads(value)]


def accepts_every_call(
    old: TemplateSignature,
    new: TemplateSignature,
    same_type: Callable[[str, str], bool] = operator.eq,
) -> bool:
    """Whether every call of *old* is still a call of *new*: the same types,
    with only defaulted parameters or a wider qualifier added."""
    if old[2] not in ("", new[2]) or len(new[1]) < len(old[1]):
        return False
    if not same_type(old[0], new[0]):
        return False
    return all(
        same_type(before.removesuffix("="), after.removesuffix("="))
        and (after.endswith("=") or not before.endswith("="))
        for before, after in zip(old[1], new[1], strict=False)
    ) and all(extra.endswith("=") for extra in new[1][len(old[1]) :])
