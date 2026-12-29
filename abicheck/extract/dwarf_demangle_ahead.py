# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Demangle in batches the linkage names a DWARF walk may ask about one by one."""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import Any

from .dwarf_die_decoder import linkage_name_strings

__all__ = ["demangled_ahead", "demangler_for"]

#: Names per ``c++filt`` call: under the demangler's cache bound.
_BATCH = 50_000


def demangled_ahead(
    dwarf: Any, exported: Collection[str], demangled_exports: Collection[str]
) -> dict[str, str]:
    """``{linkage name: text}`` for the names *dwarf*'s string tables hold whole,
    the text empty when no export has it.

    Without the in-process ``cxxfilt`` module a single ``demangle`` starts a
    ``c++filt`` process, and a C++ library has thousands of functions its
    dynamic table does not list. A name that does not stand whole in a table
    (an inline string, a merged tail) is absent, for the caller to ask singly.
    """
    if not demangled_exports:
        return {}
    from ..demangle import demangle_batch

    names = [n for n in linkage_name_strings(dwarf) if n not in exported]
    found: dict[str, str] = {}
    for at in range(0, len(names), _BATCH):
        for name, text in demangle_batch(names[at : at + _BATCH]).items():
            found[name] = text if text in demangled_exports else ""
    return found


def demangler_for(
    dwarf: Any, exported: Collection[str], demangled_exports: Collection[str]
) -> Callable[[str], str | None]:
    """``demangle``, answering from :func:`demangled_ahead` where it can."""
    ahead = demangled_ahead(dwarf, exported, demangled_exports)

    def answer(name: str) -> str | None:
        if name in ahead:
            return ahead[name]
        from ..demangle import demangle

        return demangle(name)

    return answer
