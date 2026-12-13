# SPDX-License-Identifier: Apache-2.0
"""Prove fixed C array field equivalence through scalar typedef spellings."""

from __future__ import annotations

import re

from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.snapshot import AbiSnapshot
from .c_value_slots import _array_suffix_start

_NATIVE_COMPLEX = {
    "_Complex float": (FundamentalEncoding.COMPLEX_BINARY32, 8, 4),
    "_Complex double": (FundamentalEncoding.COMPLEX_BINARY64, 16, 8),
}


def _complex_array(
    spelling: str, snapshot: AbiSnapshot
) -> tuple[tuple[str, ...], str, bool] | None:
    spelling = spelling.strip()
    start = _array_suffix_start(spelling)
    if start == len(spelling):
        return None
    bounds = tuple(re.findall(r"\[\s*([0-9]+)\s*\]", spelling[start:]))
    if not bounds or spelling[start:].count("[") != len(bounds):
        return None
    base = spelling[:start].strip()
    alias_facts: dict[str, AbiFundamental] = {}
    while base.isidentifier():
        target = snapshot.declarations.typedefs.get(base)
        fact = (snapshot.typedef_abi_facts or {}).get(base)
        if base in alias_facts or not target or fact is None or not fact.is_present:
            return None
        value = fact.value
        if value is None:
            return None
        alias_facts[base] = value
        base = target.strip()
    expected = _NATIVE_COMPLEX.get(base)
    if expected is None or any(
        (fact.encoding, fact.size, fact.align) != expected
        or fact.indirection is not Indirection.NONE
        or fact.lanes
        for fact in alias_facts.values()
    ):
        return None
    return bounds, base, bool(alias_facts)


def equivalent_c_complex_arrays(
    old_spelling: str, new_spelling: str, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    before, after = _complex_array(old_spelling, old), _complex_array(new_spelling, new)
    return (
        before is not None
        and after is not None
        and before[:2] == after[:2]
        and (before[2] or after[2])
    )
