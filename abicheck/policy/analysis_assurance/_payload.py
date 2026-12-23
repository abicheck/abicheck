# SPDX-License-Identifier: Apache-2.0
"""Scope of retained C parameters that erase the type behind a pointer."""

from __future__ import annotations

from ...compare.typedef_spelling_keys import (
    TypedefSpellingIndex,
    typedef_spelling_index,
    typedef_target,
)
from ...model.snapshot import AbiSnapshot
from ...model.surface_facts import is_header_declared, is_public_export
from ._unobserved_finding import UnobservedFinding

PAYLOAD_DIMENSION = "C void pointer payloads"
_QUALIFIERS = frozenset({"const", "volatile", "restrict", "__restrict", "__restrict__"})


def _void_pointer(
    spelling: str, snapshot: AbiSnapshot, index: TypedefSpellingIndex
) -> bool:
    """Follow unambiguous aliases across exactly one pointer indirection."""
    seen: set[str] = set()
    depth = 0
    while True:
        words = [
            w for w in spelling.replace("*", " * ").split() if w not in _QUALIFIERS
        ]
        if len(words) == 2 and words[1] == "*":
            depth += 1
            words.pop()
        if len(words) != 1 or depth > 1:
            return False
        if words[0] == "void":
            return depth == 1
        keys = index.keys_for(words[0])
        if len(keys) != 1 or keys[0] in seen:
            return False
        seen.add(keys[0])
        spelling = typedef_target(snapshot, keys[0])


def _slots(snapshot: AbiSnapshot) -> set[tuple[str, int]]:
    if not snapshot.from_headers or snapshot.elf is None:
        return set()
    slots: set[tuple[str, int]] = set()
    index = None
    for f in snapshot.declarations.functions:
        if not (
            f.is_extern_c
            and f.mangled
            and f.params
            and is_header_declared(f)
            and is_public_export(f)
        ):
            continue
        if index is None:
            index = typedef_spelling_index(snapshot)
        for position, param in enumerate(f.params):
            if _void_pointer(param.type, snapshot, index):
                slots.add((f.mangled, position))
    return slots


def payload_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    """A void pointer may also be an opaque token. Never infer a layout change."""
    if old is None or not (before := _slots(old)):
        return []
    symbols = {symbol for symbol, _ in before & _slots(new)}
    if not symbols:
        return []
    sample = ", ".join(ascii(name[:100]) for name in sorted(symbols)[:3])
    return [
        UnobservedFinding(
            PAYLOAD_DIMENSION,
            "new",
            f"C void pointer payloads unverified for {len(symbols)} shared "
            f"export(s) ({sample}). A void pointer leaves the pointee layout "
            "unspecified. For tagged payloads, run an old caller with each "
            "supported selector.",
            lowers_status=False,
        )
    ]
