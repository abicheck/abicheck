# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Telling a source file apart from the evidence-boundary tag beside it.

Source-derived findings stamp ``Change.source_location`` with the layer that
produced them (ADR-030 D10, ADR-031 D9): ``"[L5_SOURCE_GRAPH]"`` alone when no
file is known, ``"include/a.h:3 [L4_SOURCE_ABI]"`` when one is. The tag is
prose for a reader. A consumer that needs a *file* (a GitHub annotation, a
SARIF artifact location) reads it through :func:`file_location`, so the tag
never becomes a path.
"""

from __future__ import annotations

import re

#: A trailing ``[L<n>_<LAYER>]`` tag, with the space that joins it to a path.
#: A path segment such as ``src/[id]/a.h`` does not match.
_BOUNDARY_TAG = re.compile(r"(?:^|\s+)\[L[0-5]_[A-Za-z0-9_]+\]\s*$")

#: Compiler pseudo-files (``<built-in>``, ``<command-line>:1``): no such file.
_PSEUDO_FILE = re.compile(r"^<[^<>/\\]*>(?::\d+)*$")


def file_location(location: str | None) -> str | None:
    """The ``path[:line[:column]]`` part of *location*, or ``None`` when it
    names no file."""
    if not location:
        return None
    path = _BOUNDARY_TAG.sub("", location).strip()
    return None if not path or _PSEUDO_FILE.match(path) else path


__all__ = ["file_location"]
