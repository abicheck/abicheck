# SPDX-License-Identifier: Apache-2.0
"""Read byte ranges named by a Clang AST."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....model.qualified_name_split import skip_template_arguments
from ...semantic_normalizer_template_args import split_template_arguments


def source_span_reader() -> Callable[[str, int, int], str | None]:
    """A reader of byte spans from the headers an AST names, for one build.

    clang's ``offset`` values are byte offsets into the file a location names,
    so slicing decoded text by these offsets would be incorrect. The cache lives
    only for the reader's
    own lifetime, so a header rewritten between two parses is re-read, never
    served stale. A file that cannot be read yields ``None``, not an error.
    """
    cache: dict[str, bytes | None] = {}

    def span(path: str, start: int, stop: int) -> str | None:
        if path not in cache:
            try:
                cache[path] = Path(path).read_bytes()
            except OSError:
                cache[path] = None
        data = cache[path]
        if data is None or not 0 <= start < stop <= len(data):
            return None
        return data[start:stop].decode("utf-8", errors="replace")

    return span


def written_partial_arguments(
    node: dict[str, Any],
    name: str,
    file: str,
    span: Callable[[str, int, int], str | None],
    *,
    macro_spelling: bool = False,
) -> tuple[str, ...] | None:
    """Read the template-id at the declaration name, using Clang byte offsets."""
    if not file:
        return None
    loc = node.get("loc") or {}
    extent = node.get("range") or {}
    begin, end = extent.get("begin") or {}, extent.get("end") or {}
    if macro_spelling:
        points = _single_macro_spelling((begin, loc, end), file)
        if points is None:
            return None
        begin, loc, end = points
    elif any(
        k in point
        for point in (begin, loc, end)
        for k in ("expansionLoc", "spellingLoc")
    ):
        return None
    if any(point.get("file", file) != file for point in (begin, loc, end)):
        return None
    origin, start, stop, length = (
        begin.get("offset"),
        loc.get("offset"),
        end.get("offset"),
        end.get("tokLen"),
    )
    if (
        type(origin) is not int
        or type(start) is not int
        or type(stop) is not int
        or type(length) is not int
        or not 0 <= origin <= start < stop
    ):
        return None
    if origin != start:
        prefix = span(file, origin, start)
        if prefix is None or "#" in prefix:
            return None
    written = span(file, start, min(stop + length, start + 4096))
    if not written or not written.startswith(name):
        return None
    args = written[len(name) :].lstrip()
    close = skip_template_arguments(args, 0)
    if not close or args[close - 1] != ">" or "#" in args[:close]:
        return None
    return split_template_arguments(name + args[:close])


def _single_macro_spelling(
    points: tuple[dict[str, Any], ...], file: str
) -> tuple[dict[str, Any], ...] | None:
    spelling = []
    offsets = set()
    for point in points:
        origin = point.get("spellingLoc") or {}
        expansion = point.get("expansionLoc") or {}
        offset = expansion.get("offset")
        if (
            not origin
            or type(offset) is not int
            or expansion.get("isMacroArgExpansion")
            or expansion.get("file", file) != file
        ):
            return None
        spelling.append(origin)
        offsets.add(offset)
    return tuple(spelling) if len(offsets) == 1 else None
