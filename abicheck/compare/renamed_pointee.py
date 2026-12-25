# SPDX-License-Identifier: Apache-2.0
"""Whether a pointer or reference field only follows a rename of its record.

The slot stores an address either way. See the 2026-11-14 amendment of ADR-011
for the conditions.
"""

from __future__ import annotations

import re

from ..model.entities import RecordType, TypeField
from ..model.execution_cache import memoized
from ..model.snapshot import AbiSnapshot

__all__ = ["pointee_renamed"]

_TOKEN = re.compile(r"[A-Za-z_][\w:]*|&&|&|\*|\S")
_QUALIFIERS = frozenset({"const", "volatile"})
_TAGS = frozenset({"struct", "class", "union"})
_INDIRECTIONS = frozenset({"*", "&", "&&"})


@memoized(maxsize=4096)
def _split_indirect(spelling: str) -> tuple[str, str] | None:
    """(pointee name, normalized shape) of a pointer/reference spelling.

    Tokenized rather than matched by one regex: a repeated alternation of
    ``&&`` and ``&`` backtracks exponentially on a long ``&&`` run.
    """
    tokens = _TOKEN.findall(spelling)
    lead: list[str] = []
    i = 0
    while i < len(tokens) and tokens[i] in _QUALIFIERS:
        lead.append(tokens[i])
        i += 1
    if i < len(tokens) and tokens[i] in _TAGS:
        i += 1
    if i >= len(tokens) or not re.fullmatch(r"[A-Za-z_][\w:]*", tokens[i]):
        return None
    name = tokens[i]
    if name in _QUALIFIERS or name in _TAGS:
        return None
    tail = tokens[i + 1 :]
    if any(tok not in _INDIRECTIONS and tok not in _QUALIFIERS for tok in tail):
        return None
    shape = lead + tail
    if not any(tok in _INDIRECTIONS for tok in shape):
        return None
    return name, " ".join(shape)


def _same_layout(a: RecordType, b: RecordType) -> bool:
    if a.is_opaque and b.is_opaque:
        return True
    if a.size_bits is None or a.size_bits != b.size_bits:
        return False
    if a.alignment_bits != b.alignment_bits or len(a.fields) != len(b.fields):
        return False
    return all(
        fa.offset_bits is not None
        and fa.offset_bits == fb.offset_bits
        and fa.bitfield_bits == fb.bitfield_bits
        for fa, fb in zip(a.fields, b.fields)
    )


def pointee_renamed(
    old_f: TypeField, new_f: TypeField, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """Whether a pointer/reference field's pointee record was only renamed."""
    if old_f.offset_bits is None or old_f.offset_bits != new_f.offset_bits:
        return False
    if old_f.is_bitfield or new_f.is_bitfield:
        return False
    o, n = _split_indirect(old_f.type), _split_indirect(new_f.type)
    if o is None or n is None or o[1] != n[1] or o[0] == n[0]:
        return False
    old_pointee, new_pointee = old.type_by_name(o[0]), new.type_by_name(n[0])
    if old_pointee is None or new_pointee is None:
        return False
    if new.type_by_name(o[0]) is not None or old.type_by_name(n[0]) is not None:
        return False
    return _same_layout(old_pointee, new_pointee)
