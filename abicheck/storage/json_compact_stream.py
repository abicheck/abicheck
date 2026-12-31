# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Streaming re-encoding of a JSON document into compact, pure-ASCII form.

Written for ``clang -ast-dump=json`` output, which the L2 AST cache used to
store byte-for-byte. Measured on a real 1.0 GB entry: 69.6% of it was
pretty-print whitespace, and a *single* non-ASCII character (an em dash in a
doxygen comment) made CPython decode the whole document as a 2-byte-per-char
``str`` -- 1.88 GiB instead of 0.94 GiB, because ``str`` has no
narrow-with-exceptions representation. Compacting and ``\\u``-escaping gives
the same JSON value in ~30% of the bytes, and every later reader decodes it
at 1 byte per character.

**Why splitting on newlines is safe.** A raw line feed can never occur
inside a JSON string (RFC 8259 §7 requires control characters to be
escaped), so every ``\\n`` in a valid document lies *between* tokens --
hence also between UTF-8 sequences -- and a line can neither begin nor end
inside a string. Its leading and trailing JSON whitespace is therefore
always insignificant, which is the whole transformation: strip each line,
join. Each read chunk is cut before its last line feed and the partial line
carried into the next, so every compacted block holds whole lines. A
document with no line feeds at all accumulates into one block -- correct,
just not streamed; clang's output is always pretty-printed.

**Memory.** At most one chunk plus one carried partial line is held, so the
store stays flat however large the document -- the property the byte copy
this replaces was written for.

The transformation is value-preserving by construction: whitespace outside
strings is insignificant, and a ``\\uXXXX`` escape (a surrogate pair above
the BMP) denotes exactly the character it replaces. ``json.loads`` of the
output equals ``json.loads`` of the input; the tests check that
differentially.

**On its own.** This module imports nothing of abicheck, so that
``json_compact`` can run the file in a bare interpreter
(``python -I -S <this file> SOURCE TARGET START END``).
"""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import sys
from typing import BinaryIO, cast

__all__ = ["RECORD_MARK", "compact_json_stream", "compact_slice"]

_NON_ASCII = re.compile(r"[^\x00-\x7f]")

#: Small enough for a block and its lines to stay in the processor's cache.
_CHUNK = 1 << 19


def _escape_char(match: re.Match[str]) -> str:
    code = ord(match.group(0))
    if code < 0x10000:
        return f"\\u{code:04x}"
    code -= 0x10000
    return f"\\u{0xD800 + (code >> 10):04x}\\u{0xDC00 + (code & 0x3FF):04x}"


#: The include chain clang writes beside every location in an included header.
#: Every L2 reader drops it (``extract.headers.clang.locations``), so a stored
#: AST need not hold it: it is ~30% of the compact bytes and of the tree. The
#: leading comma cannot be string content -- inside a string the quote after
#: it would be escaped, and no string value is followed by a bare word.
_INCLUDED_FROM = re.compile(
    rb',[ ]?"includedFrom": \{"file": "[^"\\]*(?:\\.[^"\\]*)*"\}'
)


#: How that member starts in a block whose lines are joined.
_MEMBER = b',"includedFrom": {"file": "'


def _without_included_from(joined: bytes) -> bytes:
    """*joined* without its :data:`_INCLUDED_FROM` members.

    Cut at the member's literal start: twice as fast as the pattern, which
    still decides on a path with an escape in it or an unusual layout."""
    first, *rest = joined.split(_MEMBER)
    kept = [first]
    for part in rest:
        end = part.find(b'"')
        if part[end : end + 2] != b'"}' or b"\\" in part[:end]:
            return _INCLUDED_FROM.sub(b"", joined)
        kept.append(part[end + 2 :])
    return b"".join(kept)


def _compact(block: bytes, drop_included_from: bool = False) -> bytes:
    # A line never begins or ends inside a string (see the module docstring),
    # so its leading and trailing whitespace is always insignificant. The
    # space clang writes after each key's colon is kept: removing it safely
    # needs a tokenizer, measured at 2-5x this cost for ~4% more saving.
    # Default `bytes.strip` also drops \v/\f, which JSON forbids outside
    # strings and which cannot sit at a line edge inside one; `map` over the
    # method measured 1.29x faster than the equivalent generator.
    out = b"".join(map(bytes.strip, block.split(b"\n")))
    if drop_included_from:
        out = _without_included_from(out)
    if out.isascii():
        return out
    # Non-ASCII bytes can only sit inside strings; the block is a run of
    # whole lines, so it is also a run of whole UTF-8 sequences.
    return _NON_ASCII.sub(_escape_char, out.decode("utf-8")).encode("ascii")


#: Between two top-level declarations of a clang dump, which is indented by
#: four spaces there and nowhere else. No string holds a line feed.
_DECL_BOUNDARY = b"\n    },\n    {"
#: What the compact form writes between them: JSON whitespace, and the one
#: control character it otherwise never holds. A reader can then decode the
#: document in pieces without scanning for where a declaration ends.
RECORD_MARK = b"\r"


def _compact_records(block: bytes, drop_included_from: bool) -> bytes:
    """:func:`_compact`, with :data:`RECORD_MARK` after a top-level declaration."""
    pieces = block.split(_DECL_BOUNDARY)
    if len(pieces) == 1 or b"\r" in block:
        return _compact(block, drop_included_from)
    last = len(pieces) - 1
    return RECORD_MARK.join(
        _compact(
            (b"{" if i else b"") + piece + (b"\n}," if i < last else b""),
            drop_included_from,
        )
        for i, piece in enumerate(pieces)
    )


#: Where a block preferably ends (before the line feed): never inside an
#: ``includedFrom`` member, whose lines end otherwise.
_CUT = b"},\n"


def compact_json_stream(
    src: BinaryIO,
    dst: BinaryIO,
    chunk_size: int = _CHUNK,
    *,
    drop_included_from: bool = False,
) -> int:
    """Copy the JSON document in *src* to *dst* compact and ASCII-only.

    *drop_included_from* (a clang AST) also leaves out the ``includedFrom``
    members, except one longer than a read chunk, which is harmless. It
    also puts :data:`RECORD_MARK` between most top-level declarations, which
    :func:`load_compact_ast` reads by.

    Returns the number of bytes written. Raises ``UnicodeDecodeError`` on
    input that is not UTF-8 (clang always emits UTF-8); the caller decides
    whether that aborts the store.
    """
    compact = _compact_records if drop_included_from else _compact
    written = 0
    carry: list[bytes] = []  # the partial last line, which is not compacted yet
    while chunk := src.read(chunk_size):
        cut = chunk.rfind(_CUT) + 2
        if cut < 2:
            cut = chunk.rfind(b"\n")
        if cut < 0:
            carry.append(chunk)
            continue
        carry.append(chunk[:cut])
        out = compact(b"".join(carry), drop_included_from)
        carry = [chunk[cut:]]
        written += dst.write(out)
    if carry:
        written += dst.write(compact(b"".join(carry), drop_included_from))
    return written


class _Slice(io.RawIOBase):
    """The lines of *src* that begin in the byte range ``[start, end)``, where
    a range begins and ends at the first :data:`_CUT` from its limit on."""

    def __init__(self, src: BinaryIO, start: int, end: int) -> None:
        self._src = src
        stop = self._cut_from(end)
        begin = self._cut_from(start)
        src.seek(begin)
        self._left = stop - begin

    def _cut_from(self, offset: int) -> int:
        if not offset:
            return 0
        self._src.seek(offset)
        seen = b""
        while chunk := self._src.read(_CHUNK):
            seen += chunk
            if (at := seen.find(_CUT)) >= 0:
                return offset + at + 2
        return offset + len(seen)

    def read(self, size: int = -1) -> bytes:
        data = self._src.read(self._left if size < 0 else min(size, self._left))
        self._left -= len(data)
        return data


def compact_slice(source: str, target: str, start: int, end: int) -> None:
    """Compact a clang AST's byte range; its slices' outputs, joined in order,
    are the compact document."""
    with open(source, "rb") as src, open(target, "wb") as dst:
        part = cast(BinaryIO, _Slice(src, start, end))
        compact_json_stream(part, dst, drop_included_from=True)


#: The longest one part may take.
PART_SECONDS = 1800.0


def compact_in_parts(source: str, target: str, count: int) -> None:
    """Compact the clang AST *source* into *target* with *count* interpreters,
    this one included, each given its own byte range."""
    size = os.path.getsize(source)
    limits = [size * i // count for i in range(count + 1)]
    parts = [f"{target}.{i}" for i in range(1, count)]
    command = [sys.executable, "-I", "-S", __file__, "slice", source]
    helpers: list[subprocess.Popen[bytes]] = []
    try:
        for part, start, end in zip(parts, limits[1:-1], limits[2:], strict=True):
            # perf-ok: one child for each part, all running at once
            helpers.append(subprocess.Popen([*command, part, str(start), str(end)]))
        compact_slice(source, target, limits[0], limits[1])
        with open(target, "ab") as out:
            for helper, part in zip(helpers, parts, strict=True):
                if helper.wait(timeout=PART_SECONDS):
                    raise OSError(f"cannot compact a part of {source}")
                with open(part, "rb") as inp:
                    shutil.copyfileobj(inp, out, 1 << 20)
    finally:
        for helper in helpers:
            helper.kill()


if __name__ == "__main__":
    if sys.argv[1] == "slice":
        compact_slice(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
    else:
        compact_in_parts(sys.argv[1], sys.argv[2], int(sys.argv[3]))
