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

"""Where a source checkout or build directory keeps its build description.

Reads the filesystem only. A checkout often holds several build directories
(``build-debug``, ``build-release``); the choice between them is deterministic,
and :func:`compile_db_candidates` returns all of them so the caller can say
which one it used and what it passed over.
"""

from __future__ import annotations

import filecmp
import shutil
from pathlib import Path

from .build_query import ABICHECK_BUILD_DIR
from .build_tree_facts import has_compile_facts

COMPILE_DB_NAME = "compile_commands.json"
#: Default places to look for a compile DB, in order. ``builddir`` is the name
#: the Meson docs use for `meson setup builddir` (P12); ``build``/``_build``/
#: ``out`` cover CMake/Ninja conventions.
_BUILD_DIR_HINTS = ("", "build", "builddir", "out", "_build", "cmake-build-debug")

#: A stale in-tree build dir of an older abicheck. Its flags may be outdated, so
#: it must not short-circuit a fresh out-of-tree query (Codex P2).
_STALE_DIRS = frozenset({ABICHECK_BUILD_DIR})


def _build_dirs(directory: Path, skip: frozenset[str]) -> list[Path]:
    """*directory*'s conventional build dirs, then every other subdirectory.

    The second part stays at depth 1 to remain cheap, and is sorted, so a
    non-standard but common name (``cmake-build-debug-gcc``, ``build-release``,
    a preset's dir) is still found, always in the same order.
    """
    hints = [
        directory / h if h else directory for h in _BUILD_DIR_HINTS if h not in skip
    ]
    try:
        children = sorted(
            p for p in directory.iterdir() if p.name not in skip and p.is_dir()
        )
    except OSError:
        children = []
    return list(dict.fromkeys([*hints, *children]))


def compile_db_candidates(
    directory: Path, skip: frozenset[str] = frozenset()
) -> list[Path]:
    """Every distinct ``compile_commands.json`` under *directory*, best first.

    A link to, or an identical copy of, an earlier candidate is the same
    database and is left out.
    """
    found: list[Path] = []
    for build_dir in _build_dirs(directory, skip):
        candidate = build_dir / COMPILE_DB_NAME
        if candidate.is_file() and not any(_same_file(candidate, f) for f in found):
            found.append(candidate)
    return found


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b) or filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def find_compile_db_in_dir(
    directory: Path, skip: frozenset[str] = frozenset()
) -> Path | None:
    """The compile database ``--build-info <dir>`` and auto-discovery both use."""
    return next(iter(compile_db_candidates(directory, skip)), None)


def compile_db_at(path: Path) -> Path | None:
    """Resolve a build-info input to a concrete ``compile_commands.json``.

    An explicit file is honoured as the compile DB whatever its name (the user
    pointed straight at it); a directory is searched.
    """
    if path.is_file():
        return path
    return find_compile_db_in_dir(path) if path.is_dir() else None


def autodiscover_compile_db(source_tree: Path | None) -> Path | None:
    """Best-effort search for a ``compile_commands.json`` inside a source tree."""
    if source_tree is None or not source_tree.is_dir():
        return None
    return find_compile_db_in_dir(source_tree, _STALE_DIRS)


def find_build_tree(directory: Path | None) -> Path | None:
    """A configured build dir that describes its compiles without a database.

    That is a CMake File API reply (any generator), or a ``build.ninja`` when
    ``ninja`` is installed to print it.
    """
    if directory is None or not directory.is_dir():
        return None
    ninja = shutil.which("ninja") is not None
    for build_dir in _build_dirs(directory, _STALE_DIRS):
        if has_compile_facts(build_dir, ninja=ninja):
            return build_dir
    return None


def passed_over(used: Path, searched: Path | None) -> str:
    """The advisory naming other databases *searched* holds, or ``""``."""
    if searched is None or not searched.is_dir():
        return ""
    others = [
        c
        for c in compile_db_candidates(searched, _STALE_DIRS)
        if not _same_file(c, used)
    ]
    if not others:
        return ""
    shown = ", ".join(_under(o, searched) for o in others[:5])
    more = f" and {len(others) - 5} more" if len(others) > 5 else ""
    return (
        f"build_dirs: several build directories found; using {_under(used, searched)}, "
        f"not {shown}{more}. Name the one the library is shipped from with "
        "--build-info or build.compile_db"
    )


def _under(path: Path, root: Path) -> str:
    return str(path.relative_to(root)) if path.is_relative_to(root) else path.name
