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

"""Compact storage of ``clang -ast-dump=json`` documents.

:mod:`.json_compact_stream` is the re-encoding. This module applies it to an
AST document on disk (:func:`compacted_ast`), reads the result back
(:func:`load_compact_ast`) and readies a stored entry (:func:`open_cached_entry`).
"""

from __future__ import annotations

import errno
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TextIO

import abicheck.deadline as deadline

from . import json_compact_stream
from .cache_integrity import entry_intact, record_digest
from .json_compact_stream import PART_SECONDS, compact_json_stream

__all__ = [
    "CompactedAst",
    "compact_json_stream",
    "compacted_ast",
    "load_compact_ast",
    "migrate_legacy_entry",
    "open_cached_entry",
]


#: Records decoded together, and the text read at a time.
_DECODE_CHARS = 16 << 20


def _record_groups(fh: TextIO) -> Iterator[str]:
    """The document cut at record marks into runs of about a read's length."""
    parts: list[str] = []
    while text := fh.read(_DECODE_CHARS):
        cut = text.rfind("\r")
        if cut < 0:
            parts.append(text)
            continue
        parts.append(text[:cut])
        yield "".join(parts)
        parts = [text[cut + 1 :]]
    yield "".join(parts)


def _decode_records(fh: TextIO) -> Any:
    groups = _record_groups(fh)
    head = next(groups)
    following = next(groups, None)
    if following is None:
        return json.loads(head)
    # Every group but the last ends in the comma that followed its last record.
    root = json.loads(_without_comma(head) + "]}")
    decls = _some(root["inner"])
    del head
    for group in groups:
        # perf-ok: each pass decodes another run of the document, once
        decls.extend(_some(json.loads(f"[{_without_comma(following)}]")))
        following = group
    tail = json.loads('{"inner": [' + following)
    decls.extend(_some(tail.pop("inner")))
    root.update(tail)
    return root


def _some(decls: list[Any]) -> list[Any]:
    """*decls*, refused when empty: a mark stands between two declarations."""
    if not decls:
        raise ValueError("no declaration beside a record mark")
    return decls


def _without_comma(group: str) -> str:
    if not group.endswith(","):
        raise ValueError("no comma before a record mark")
    return group[:-1]


def load_compact_ast(path: Path) -> Any:
    """The tree of the AST document at *path*, as ``json.load`` returns it.

    A document with record marks is decoded a run of declarations at a time.
    ``json.load`` holds the whole text beside the tree built from it, which on
    a 780 MB document is where a dump's memory peaks. Anything unexpected is
    decoded whole, so the error of a malformed document is ``json.load``'s.
    """
    try:
        with path.open(encoding="ascii", newline="") as fh:
            return _decode_records(fh)
    except (ValueError, KeyError, AttributeError, TypeError):
        with path.open("rb") as raw:  # bytes: json detects the encoding
            return json.load(raw)


log = logging.getLogger(__name__)

_DISK_FULL = frozenset({errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)})

#: A document this long is compacted by processes of its own, this many.
_OWN_PROCESS_BYTES = 256 << 20
_OWN_PROCESSES = 3


def _compact_elsewhere(source: Path, target: Path) -> bool:
    """Compact *source* into *target* in child interpreters: the work holds the
    GIL, and a dump's other thread is busy meanwhile. ``False`` when that could
    not be done."""
    script = json_compact_stream.__file__
    if not sys.executable or not script or not os.path.isfile(script):
        return False
    count = max(1, min(_OWN_PROCESSES, (os.cpu_count() or 1) - 1))
    if os.name != "posix":
        count = 1  # an expired deadline stops only the direct child there
    command = [sys.executable, "-I", "-S", script, str(source), str(target), str(count)]
    try:
        return (
            deadline.run_bounded(
                command,
                timeout=PART_SECONDS,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        for part in range(1, count):
            target.with_name(f"{target.name}.{part}").unlink(missing_ok=True)


class CompactedAst:
    """A compacted copy of one AST document, pending publication.

    Created by :func:`compacted_ast`. ``path`` is what every reader of the
    freshly dumped AST should read -- the compact form parses faster and at
    1 byte per character -- and :meth:`publish` moves it into the cache
    atomically (``os.replace`` within one directory), which is why the copy
    is written next to the cache entry rather than beside clang's output.
    """

    def __init__(self, source: Path, compact: Path | None) -> None:
        self._source = source
        self._compact = compact

    @property
    def path(self) -> Path:
        return self._compact if self._compact is not None else self._source

    def publish(self, cached: Path) -> None:
        """Install this document as the cache entry *cached*.

        Falls back to a streamed byte copy of the original when compaction
        was not possible, so a cache entry is written either way.
        """
        if self._compact is not None and self._compact.parent == cached.parent:
            os.replace(self._compact, cached)
            self._compact = None
            record_digest(cached)
            return
        fd, tmp = tempfile.mkstemp(dir=str(cached.parent), prefix=f".{cached.name}.")
        try:
            with os.fdopen(fd, "wb") as out, self.path.open("rb") as inp:
                shutil.copyfileobj(inp, out)
            os.replace(tmp, cached)
            record_digest(cached)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise


@contextmanager
def compacted_ast(source: Path, work_dir: Path | None) -> Iterator[CompactedAst]:
    """Compact *source* into a temp file in *work_dir* for the block's duration.

    *work_dir* is the cache directory when the document will be cached (so
    :meth:`CompactedAst.publish` is a rename), else ``None`` for a temp file
    beside *source*. Any failure to compact -- disk full, a non-UTF-8 byte --
    degrades to reading *source* itself, never to an error: compaction is an
    optimization of the store, not a condition of it. Whatever was not
    published is removed on exit.
    """
    directory = work_dir if work_dir is not None else source.parent
    compact: Path | None = None
    try:
        fd, name = tempfile.mkstemp(dir=str(directory), prefix=".ast.", suffix=".json")
        compact = Path(name)
        os.close(fd)
        size = source.stat().st_size
        if size < _OWN_PROCESS_BYTES or not _compact_elsewhere(source, compact):
            with compact.open("wb") as dst, source.open("rb") as src:
                compact_json_stream(src, dst, drop_included_from=True)
    except (OSError, UnicodeDecodeError) as exc:
        if compact is not None:
            compact.unlink(missing_ok=True)
        compact = None
        if isinstance(exc, OSError) and exc.errno in _DISK_FULL:
            log.warning(
                "no space left in %s to compact the clang AST; reading the "
                "original instead, which needs several times the memory. Free some "
                "space there, or move it: a persistent cache is under "
                "XDG_CACHE_HOME (LOCALAPPDATA on Windows), temporary files under "
                "ABICHECK_TEMPORARY_SNAPSHOT_DIR or TMPDIR.",
                directory,
            )
    except BaseException:  # the run's deadline
        if compact is not None:
            compact.unlink(missing_ok=True)
        raise
    doc = CompactedAst(source, compact)
    try:
        yield doc
    finally:
        if doc._compact is not None:
            doc._compact.unlink(missing_ok=True)


_SNIFF = 64 << 10


def migrate_legacy_entry(path: Path) -> bool:
    """Rewrite a pretty-printed cache entry at *path* into compact form, in place.

    Entries written before compaction-at-store landed stay pretty-printed
    forever otherwise -- measured at ~70% whitespace and, when one non-ASCII
    character is present, decoded at 2 bytes per character: roughly half of
    the clang backend's peak RSS on a warm run. Compact output never holds a
    line feed (every one is stripped), so a line feed in the first
    ``_SNIFF`` bytes identifies a legacy entry; a compact entry costs one
    small read. The rewrite is atomic (temp file + ``os.replace`` in the same
    directory), so a concurrent reader sees the old or the new document,
    both the same JSON value. Returns whether the entry was rewritten; any
    failure leaves the entry untouched -- migration is an optimization.
    """
    try:
        with path.open("rb") as fh:
            head = fh.read(_SNIFF)
    except OSError:
        return False
    if b"\n" not in head:
        return False
    tmp: Path | None = None
    try:
        fd, name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
        tmp = Path(name)
        with os.fdopen(fd, "wb") as dst, path.open("rb") as src:
            compact_json_stream(src, dst)
        os.replace(tmp, path)
    except (OSError, UnicodeDecodeError):
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        return False
    # The old sidecar (if any) described the pretty bytes.
    record_digest(path)
    return True


def open_cached_entry(path: Path) -> bool:
    """Ready the AST cache entry at *path* for reading.

    ``False`` (the entry evicted) when it fails its content digest, else
    ``True`` with a pre-compaction pretty entry migrated in place. The order
    is the point: migration re-records the digest, so migrating first would
    launder an edited entry into a "valid" one.
    """
    if not entry_intact(path):
        return False
    migrate_legacy_entry(path)
    return True
