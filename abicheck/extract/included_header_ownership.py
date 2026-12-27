# SPDX-License-Identifier: Apache-2.0
"""Who owns a project header that a listed public header includes.

``-H lib.h`` names what a client includes. A client of ``lib.h`` also sees
every header that ``lib.h`` includes, whether or not the run says so again with
``-I`` or lists each file. A header parse starts at the listed headers only, so
a declaration it records outside them is in that include closure.

That alone is no statement that the header is public: it creates no export
obligation. It does refute "private", the origin that public-surface scoping
drops findings on. So such a header is unplaced (``ScopeOrigin.UNKNOWN``)
unless the run states a boundary, or the header's own path says it is internal.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

Segments = tuple[str, ...]

#: Path segments that mark a project-private header tree.
PRIVATE_SEGMENTS: frozenset[str] = frozenset(
    {"detail", "details", "internal", "private", "impl", "_impl"}
)
#: Basename suffixes that mark a private header (``foo_p.h``, ``foo-private.hpp``).
#: ``_impl.hpp`` is absent: it often holds the bodies of public templates.
PRIVATE_SUFFIXES: tuple[str, ...] = (
    "_p.h",
    "_impl.h",
    *(
        f"{separator}{mark}{extension}"
        for separator in "_-"
        for mark in ("internal", "priv", "private")
        for extension in (".h", ".hh", ".hpp", ".hxx")
    ),
)
#: Whole basenames (without the extension) that do the same.
_PRIVATE_STEMS = frozenset({"internal", "private", "detail", "impl"})


def parsed_include_closure(
    snapshot: AbiSnapshot,
    public_headers: Sequence[Path | str] | None,
    public_header_dirs: Sequence[Path | str] | None,
    parsed_headers: Sequence[Path | str] | None,
) -> bool:
    """Whether a declaration of *snapshot* outside the listed headers is there
    because one of them includes it, and the run states no boundary.

    A declared directory is a boundary, and so is a parsed header that the
    public list leaves out. Debug information gives no such evidence: it also
    names the headers that only a source file includes."""
    if not snapshot.from_headers or public_header_dirs or not parsed_headers:
        return False
    public = {os.path.realpath(header) for header in public_headers or ()}
    return public.issuperset(os.path.realpath(header) for header in parsed_headers)


def names_itself_private(header: Segments, public_headers: Sequence[Segments]) -> bool:
    """Whether *header*'s path marks it internal, relative to the public tree.

    Directories shared with a listed public header say nothing about this one:
    a whole checkout can live below a directory named ``internal``.
    """
    if not header:
        return False
    shared = 0
    for public in public_headers:
        common = 0
        for left, right in zip(header[:-1], public[:-1]):
            if left != right:
                break
            common += 1
        shared = max(shared, common)
    base = header[-1].lower()
    return (
        any(segment.lower() in PRIVATE_SEGMENTS for segment in header[shared:-1])
        or base.endswith(PRIVATE_SUFFIXES)
        or base.partition(".")[0] in _PRIVATE_STEMS
    )


def under_a_public_header(header: Segments, public_headers: Sequence[Segments]) -> bool:
    """Whether *header* sits in or below the directory of a listed header.

    That is where a quoted ``#include`` looks first, so the two ship together.
    A header elsewhere can belong to another project."""
    return any(
        len(public) > 1 and header[: len(public) - 1] == public[:-1]
        for public in public_headers
    )
