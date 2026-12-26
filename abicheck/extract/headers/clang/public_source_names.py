# SPDX-License-Identifier: Apache-2.0
"""Which rows of ``source_names`` a public header declares."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin

if TYPE_CHECKING:
    from .source_names import SourceNameEntry

__all__ = ["public_header_predicate", "public_source_names"]


def public_source_names(
    entries: list[SourceNameEntry] | None,
    headers: list[tuple[str, ...]],
    dirs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, str] | None:
    """The rows a public header declares; ``None`` when not modelled."""
    if entries is None or not have_public_set:
        return None
    public = public_header_predicate(headers, dirs)
    return {
        key: value for key, value, file in sorted(entries) if not file or public(file)
    }


def public_header_predicate(
    headers: list[tuple[str, ...]], dirs: list[tuple[str, ...]]
) -> Callable[[str], bool]:
    """Whether a file is a public header, answered once per file."""
    known: dict[str, bool] = {}

    def public(file: str) -> bool:
        if file not in known:
            origin = classify_origin(file, headers, dirs, have_public_set=True)
            known[file] = origin == ScopeOrigin.PUBLIC_HEADER
        return known[file]

    return public
