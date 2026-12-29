# Copyright 2026 Nikolay Petrov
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

"""Content digests of the files a header parse can read (ADR-062 D11).

One owner for the *identity* half of every header-parse cache key: the
whole-snapshot key (``workflows.dump.cache.key``) and the header-AST keys
(``extract.headers.ast_config``) fold these digests instead of mtimes.

* :func:`file_digest` -- SHA-256 of a file's bytes. A process-wide memo keyed
  by the file's stat signature avoids re-reading an unchanged file; the stat
  fields only decide whether the memo may be *reused*, they never enter a
  digest (D11: "size and mtime may be used to avoid recomputing a digest, but
  never to define semantic identity"). That is also why nothing here can
  repeat the reverted castxml L4 fold: no device, inode or mtime reaches a key.
* :func:`tree_digest` -- the digest of every regular file under an include
  root, whatever its suffix. The preprocessor opens ``#include "x.def"`` and
  ``#include <vector>`` exactly like ``x.h``, so a suffix filter is an
  under-approximation of the parse's inputs (the closed known gap "the cache
  keys walk include trees only over ``CACHE_HEADER_SUFFIXES``").
* :func:`compiler_search_dirs` -- the compiler's own ``#include <...>``
  search list (``-E -v``), memoized per tool identity. The keys fold it by
  spelling; the headers a parse read under it are validated by the entry's
  dependency manifest (:mod:`.cache_dep_manifest`).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from pathlib import Path

import abicheck.deadline as deadline

from ..model.execution_cache import request_key
from ..model.execution_cache_scoped import ScopedCache
from ..storage.persistent_cache import persistent_cache_enabled
from . import cache_digest_store, cache_tree_bounds
from .cache_header_scan import iter_cache_input_rel_parts

__all__ = [
    "tree_digest_scope",
    "compiler_search_dirs",
    "excluding_run_outputs",
    "env_include_material",
    "file_digest",
    "root_digest",
    "flush_digest_store",
    "parse_include_search_dirs",
    "search_dirs_material",
    "tree_digest",
]

_LOCK = threading.Lock()

#: Absolute paths this run writes and so can never be one of its parses'
#: inputs (:func:`excluding_run_outputs`).
_RUN_OUTPUTS: ContextVar[frozenset[str]] = ContextVar(
    "abicheck_run_outputs", default=frozenset()
)


@contextmanager
def excluding_run_outputs(paths: Iterable[Path | str | None]) -> Iterator[None]:
    """Leave *paths* -- the files this run is about to write -- out of every
    :func:`tree_digest` taken inside the block.

    A dump's ``-o`` file often sits under an include root (the header's own
    directory is one), and it is rewritten each run with a new
    ``created_at``. Hashed into the key, it made every cache entry
    unreachable: each run's key named the previous run's output. The file
    is written after the parse, so it is never an input of it; if a header
    did ``#include`` it, the parse's dependency manifest still records and
    verifies it, so leaving it out of the key cannot serve a stale entry.
    """
    absolute = frozenset(
        os.path.abspath(os.fspath(p)) for p in paths if p is not None and str(p) != "-"
    )
    token = _RUN_OUTPUTS.set(_RUN_OUTPUTS.get() | absolute)
    try:
        yield
    finally:
        _RUN_OUTPUTS.reset(token)


#: ``path -> (stat signature, digest)``. Process-wide: the signature check makes
#: a stale entry unreachable, so the memo never needs a run scope to be correct.
_FILE_MEMO: dict[str, tuple[tuple[int, ...], str]] = {}

#: Entries added since the on-disk store was last written.
_DIRTY: dict[str, tuple[tuple[int, ...], str]] = {}
#: Whether the on-disk store has been merged into :data:`_FILE_MEMO`.
_STORE_STATE = {"loaded": False}

#: ``(tool identity, cpp) -> search dirs``.
_SEARCH_DIR_MEMO: dict[tuple[str, bool], tuple[str, ...]] = {}

#: A file whose mtime is this close to "now" is digested but not memoized:
#: a second write inside the same timestamp tick, with the same size, would
#: otherwise leave the signature unchanged ("racy git"). Two seconds covers
#: the coarsest common filesystem granularity (FAT, some network mounts).
_RACY_WINDOW_NS = 2_000_000_000


#: Whether a stat signature sees an in-place rewrite that restored size and
#: mtime. It does where ``st_ctime_ns`` is the inode change time (POSIX). On
#: Windows it is the file's *creation* time (Python 3.12+ deprecates it as
#: such), so nothing in the signature moves on that rewrite: an entry persisted
#: by an earlier process could then be served for different bytes. There the
#: on-disk store is neither read nor written; the in-process memo remains,
#: still guarded by the racy-mtime window below.
_STORE_SIGNATURES_TRUSTED = sys.platform != "win32"


def _store_in_use() -> bool:
    return _STORE_SIGNATURES_TRUSTED and persistent_cache_enabled()


def _signature(st: os.stat_result) -> tuple[int, ...]:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def file_digest(path: Path | str) -> str:
    """SHA-256 of *path*'s bytes, or a fixed marker for a non-regular file.

    Raises :class:`OSError` when *path* cannot be opened or read; callers
    fold their own marker for that case.
    """
    key = os.fspath(path)
    # Fast path: a stat-validated memo hit needs no open/read.
    try:
        pre = os.stat(key)
    except OSError:
        pre = None
    if pre is not None and not stat.S_ISREG(pre.st_mode):
        return "nonregular"  # not even opened: opening a device can act on it
    if pre is not None:
        _load_store_once()
        with _LOCK:
            hit = _FILE_MEMO.get(key)
        if hit is not None and hit[0] == _signature(pre):
            return hit[1]
    fd = os.open(key, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "nonregular"
        sig = _signature(st)
        _load_store_once()
        with _LOCK:
            hit = _FILE_MEMO.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
        h = hashlib.sha256()
        with os.fdopen(os.dup(fd), "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 16), b""):
                h.update(chunk)
        digest = h.hexdigest()
    finally:
        os.close(fd)
    if time.time_ns() - st.st_mtime_ns > _RACY_WINDOW_NS:
        with _LOCK:
            _FILE_MEMO[key] = (sig, digest)
            _DIRTY[key] = (sig, digest)
    return digest


def _load_store_once() -> None:
    """Merge the on-disk digest store into the memo, once per process."""
    if _STORE_STATE["loaded"]:
        return
    entries = cache_digest_store.load_entries() if _store_in_use() else {}
    with _LOCK:
        if _STORE_STATE["loaded"]:
            return
        for k, v in entries.items():
            _FILE_MEMO.setdefault(k, v)
        _STORE_STATE["loaded"] = True


def flush_digest_store() -> None:
    """Persist entries memoized since the last flush (best-effort)."""
    with _LOCK:
        pending = dict(_DIRTY)
        _DIRTY.clear()
    if _store_in_use():
        cache_digest_store.save_entries(pending)


def _marked_digest(path: Path | str) -> str:
    try:
        return file_digest(path)
    except OSError:
        return "unreadable"


def tree_digest(root: Path | str) -> str:
    """Digest of every file a parse could open under *root*.

    A regular file digests as itself; a directory as the ordered
    ``(relative path, content digest)`` sequence of
    :func:`~.cache_header_scan.iter_cache_input_rel_parts`; anything else as a
    fixed marker. A tree no key may digest (the root of a running system, or
    one with too many files) is :data:`~.cache_tree_bounds.UNDIGESTED`, which
    no cache stores or serves. Paths inside a directory are hashed relative to it, so the
    digest is a property of the tree's content, and the caller decides
    whether the root's own spelling is part of its key.
    """
    return _tree_digest(root, listing_only=frozenset())


#: Suffixes whose files enter :func:`root_digest` by name only. Their content
#: is never read by a header-reading Python pass (those walk
#: ``CACHE_HEADER_SUFFIXES``); a parse that ``#include``s one records it in
#: the entry's dependency manifest, which validates its content instead.
_LISTED_ONLY_SUFFIXES = frozenset(
    ".json .zst .gz .xz .bz2 .zip .log .txt .md .html .xml .sarif .csv .o .obj "
    ".a .so .dll .dylib .lib .pdb .pyc .tmp .lock".split()
)


def root_digest(root: Path | str) -> str:
    """Key material for a project include root (ADR-062 D11, 2026-12 note).

    Like :func:`tree_digest` -- every file's relative path, so a file that
    appears or disappears still changes the key -- except that a file with
    a suffix in :data:`_LISTED_ONLY_SUFFIXES` enters by name only. Reports,
    logs and snapshots written beside the headers (a ``compare -o``, a
    ``dump -o`` of an earlier run) then no longer change the key each time
    they are rewritten. A parse that did read such a file lists it in its
    depfile, so the entry's dependency manifest validates it; a parse with
    no depfile records this root's full :func:`tree_digest` instead
    (:class:`~.cache_dep_manifest.ParseDeps`'s no-depfile witness).
    """
    return _tree_digest(root, listing_only=_LISTED_ONLY_SUFFIXES)


def content_tree_digest(root: Path | str) -> str:
    """:func:`tree_digest` with every file's content, run outputs included.

    For a dependency manifest that must witness everything a parse could
    have read (no depfile said which): a run's own output rewritten under
    a root is exactly such a file when a header includes it."""
    return _tree_digest(root, listing_only=frozenset(), honor_outputs=False)


_TREE_MEMO = ScopedCache("abicheck.extract.cache_input_digest.tree_digest")


def content_tree_witness(root: Path | str) -> str:
    """:func:`content_tree_digest` as a *before-parse* witness, shared within
    one request (:func:`tree_digest_scope`).

    A witness only has to predate the parse it guards. One taken earlier in
    the same request does: the parse's own after-parse check
    (``ParseDeps.manifest``) still walks the tree fresh, so an edit made
    since the shared witness makes that check fail and the parse stores
    nothing, as it would for an edit made during the parse. Never use this
    for the after-parse side.
    """
    return _TREE_MEMO.get_or_compute(
        request_key(witness=Path(root).absolute()),
        lambda: content_tree_digest(root),
    )


def tree_digest_scope() -> AbstractContextManager[None]:
    """Share each cache-key tree digest within one request.

    One dump keys several caches on the same include roots (``/usr/include``
    alone is 4,000+ files), each walking and hashing the whole tree again;
    inside the scope the second and later asks are served from the first.
    The memo belongs to the request's execution context (a worker started
    with ``contextvars.copy_context()`` shares it; an overlapping request
    never does). :func:`content_tree_digest` is never memoized: it witnesses
    a parse before and after, and must see an edit made in between. Resolved
    quoted-include paths are shared over the same scope.
    """
    return _tree_and_include_scope()


@contextmanager
def _tree_and_include_scope() -> Iterator[None]:
    from .quoted_include_expansion import include_resolution_scope

    with _TREE_MEMO.scope(), include_resolution_scope():
        yield


def _tree_digest(
    root: Path | str, *, listing_only: frozenset[str], honor_outputs: bool = True
) -> str:
    # A run's own output keeps its *name* in the digest (its appearance can
    # change what `__has_include` selects) but not its rewritten content.
    outputs = _RUN_OUTPUTS.get() if honor_outputs else frozenset()
    if not honor_outputs:  # a parse witness: always the tree as it is now
        return _walk_tree_digest(root, listing_only, outputs)
    return _TREE_MEMO.get_or_compute(
        # Not ``abspath``: collapsing ``..`` lexically would let
        # ``/base/link/..`` (through a symlink) share ``/base``'s digest.
        request_key(
            root=Path(root).absolute(), listing_only=listing_only, outputs=outputs
        ),
        lambda: _walk_tree_digest(root, listing_only, outputs),
    )


def _stat_material(path: str) -> str:
    try:
        return repr(_signature(os.stat(path)))
    except OSError:
        return "unreadable"


def _walk_tree_digest(
    root: Path | str,
    listing_only: frozenset[str],
    outputs: frozenset[str],
) -> str:
    p = Path(root)
    try:
        if p.is_file():
            return "file:" + _marked_digest(p)
        if not p.is_dir():
            return "missing"
        if cache_tree_bounds.is_live_system_root(p):
            return cache_tree_bounds.UNDIGESTED
    except OSError:
        return "unreadable"
    h = hashlib.sha256()
    try:
        children = iter_cache_input_rel_parts(p)
    except cache_tree_bounds.TreeTooLarge:
        return cache_tree_bounds.UNDIGESTED
    except OSError:
        return "unreadable"
    base = os.fspath(p)
    sep = os.sep
    join = os.path.join
    absolute_base = os.path.abspath(base) if outputs else base
    splitext = os.path.splitext
    # No later run reads what this one's keys name, and within the run a stat
    # tells an edited file: reading the whole tree would buy nothing.
    entry_digest = _marked_digest if persistent_cache_enabled() else _stat_material
    for parts in children:
        h.update(sep.join(parts).encode("utf-8", "surrogateescape"))
        h.update(b"\x00")
        if outputs and join(absolute_base, *parts) in outputs:
            h.update(b"output\x00")
            continue
        if listing_only and splitext(parts[-1])[1].lower() in listing_only:
            h.update(b"listed\x00")
            continue
        h.update(entry_digest(join(base, *parts)).encode())
        h.update(b"\x00")
    flush_digest_store()
    return ("root:" if listing_only else "dir:") + h.hexdigest()


def parse_include_search_dirs(stderr: str) -> list[str]:
    """The ``#include <...>`` block of a GNU/clang ``-E -v`` stderr, in order.

    Pure and string-only. The block sits between ``#include <...> search
    starts here:`` and ``End of search list.``, one directory per indented
    line (Darwin appends `` (framework directory)``); the preceding quote
    block lists ``-iquote`` dirs and is not captured.
    """
    dirs: list[str] = []
    in_block = False
    for line in stderr.splitlines():
        stripped = line.strip()
        if "<...> search starts here:" in stripped:
            in_block = True
            continue
        if stripped.startswith("End of search list."):
            break
        if in_block and stripped:
            dirs.append(stripped.split(" (", 1)[0].strip())
    return dirs


def _tool_content_identity(cc_bin: str) -> str:
    selected = shutil.which(cc_bin) or cc_bin
    try:
        return f"{selected}={file_digest(os.path.realpath(selected))}"
    except OSError as exc:
        return f"{selected}=unavailable:{type(exc).__name__}"


def compiler_search_dirs(cc_bin: str, *, cpp: bool) -> tuple[str, ...]:
    """The existing ``#include <...>`` directories *cc_bin* searches.

    Memoized per tool identity (resolved path and content digest), so an
    in-place compiler upgrade re-probes. Best-effort: a missing compiler or
    a failed probe yields ``()``; the caller's key already folds the
    compiler's identity, so an absent list cannot alias a present one.
    """
    identity = _tool_content_identity(cc_bin)
    memo_key = (identity, cpp)
    with _LOCK:
        hit = _SEARCH_DIR_MEMO.get(memo_key)
    if hit is not None:
        return hit
    try:
        with deadline.deadline_scope(deadline.PROBE_HANG_TIMEOUT_S):
            proc = deadline.run_bounded(
                [cc_bin, "-E", "-x", "c++" if cpp else "c", "-v", "-"],
                input="",
                capture_output=True,
                text=True,
                timeout=deadline.PROBE_HANG_TIMEOUT_S,
            )
        dirs = tuple(
            d for d in parse_include_search_dirs(proc.stderr or "") if Path(d).is_dir()
        )
    except (OSError, subprocess.SubprocessError, deadline.DeadlineExceeded):
        dirs = ()
    with _LOCK:
        _SEARCH_DIR_MEMO[memo_key] = dirs
    return dirs


def search_dirs_material(cc_bin: str, *, cpp: bool) -> str:
    """Key material: *cc_bin*'s built-in search dirs, by spelling and order.

    Their content is validated per entry by the dependency manifest
    (:mod:`.cache_dep_manifest`): only the headers a parse read are checked,
    never every file under the directories."""
    return "\x00".join(compiler_search_dirs(cc_bin, cpp=cpp))


def env_include_material() -> str:
    """Key material for ``CPATH``/``C_INCLUDE_PATH``/``CPLUS_INCLUDE_PATH``.

    Every frontend inherits the process environment, so these add search
    directories no argument names: fold each variable's value *and* the
    content of every directory it lists. Unset and empty both key as empty.
    """
    from .compiler_driver import ENV_INCLUDE_VARS

    parts: list[str] = []
    for var in ENV_INCLUDE_VARS:
        value = os.environ.get(var, "")
        dirs = [d for d in value.split(os.pathsep) if d]
        parts.append(f"{var}={value}=" + ",".join(tree_digest(d) for d in dirs))
    return "env:" + "\x00".join(parts)
