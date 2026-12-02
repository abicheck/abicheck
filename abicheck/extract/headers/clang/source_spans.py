# SPDX-License-Identifier: Apache-2.0
"""Read byte ranges named by a Clang AST."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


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
