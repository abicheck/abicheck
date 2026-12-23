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

"""``sources.exclude`` and ``sources.public_headers``: what source collection covers.

Both keys hold paths or globs relative to the ``--sources`` tree. ``*`` and
``?`` stay inside one path component, ``**`` spans any number of them, and a
pattern that matches a directory covers everything below it.

``sources.exclude`` drops the compile units it matches from the L3-L5 evidence
and the headers it matches from ``sources.public_headers``. It narrows
*evidence*, so the narrowing is recorded: the extractor ledger names every
dropped unit, the source surface keeps the rule, and
:mod:`.source_exclusion_compare` lets a comparison tell "removed" from "no longer
looked at". It does not touch the ``-H`` header parse; that is
``scope.exclude_headers``.
"""

from __future__ import annotations

import dataclasses
import glob
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..model.execution_cache import memoized
from .adapters.adapter_shared import derive_build_options
from .build_evidence import BuildEvidence
from .model import ExtractorRecord
from .source_exclusion_compare import COVERAGE_KEY
from .source_extractors.clang_public_roots import _looks_like_public_header

if TYPE_CHECKING:
    from .source_abi import SourceAbiSurface

EXCLUDE_RECORD = "sources_exclude"
PUBLIC_HEADERS_RECORD = "sources_public_headers"

#: How many dropped units the ledger's one-line detail names; the surface
#: coverage carries all of them.
_NAMED_UNITS = 20


def _component_regex(component: str) -> str:
    """One path component's glob as a regex that never crosses ``/``."""
    out: list[str] = []
    i = 0
    while i < len(component):
        c = component[i]
        i += 1
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[" and (end := component.find("]", i + 1)) != -1:
            body = component[i:end].replace("\\", r"\\")
            negate = body[0] in "!^"
            out.append(f"[^/{body[1:]}]" if negate else f"[{body}]")
            i = end + 1
        else:
            out.append(re.escape(c))
    return "".join(out)


@memoized(maxsize=256)
def _pattern_regex(pattern: str) -> re.Pattern[str]:
    parts = [p for p in pattern.replace("\\", "/").split("/") if p not in ("", ".")]
    regex = "/" if pattern.startswith("/") else ""
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part == "**":
            regex += ".*" if last else "(?:[^/]+/)*"
        else:
            regex += _component_regex(part) + ("" if last else "/")
    # A match on a directory covers what is below it.
    return re.compile(regex + "(?:/.*)?")


def _spellings(path: str, tree: Path) -> tuple[str, ...]:
    """How *path* can be named by a pattern: absolute, and relative to *tree*.

    A path outside the tree is still the tree's file when the build ran in
    another checkout (``--build-info`` from a CI machine): its longest tail that
    exists in the tree, at least ``dir/name``, stands for it. Anything else
    outside the tree -- a generated file in a build directory -- has only its
    absolute spelling, so ``**/test/**`` cannot match it through a directory
    *above* the checkout.
    """
    absolute = os.path.normpath(path).replace("\\", "/")
    for root in dict.fromkeys((os.path.abspath(tree), os.path.realpath(tree))):
        root = root.replace("\\", "/").rstrip("/") + "/"
        if absolute.startswith(root):
            return (absolute, absolute[len(root) :])
    parts = [p for p in absolute.split("/") if p]
    for start in range(1, len(parts) - 1):
        tail = "/".join(parts[start:])
        if (tree / tail).is_file():
            return (absolute, tail)
    return (absolute,)


def matching_pattern(path: str, tree: Path, patterns: Sequence[str]) -> str | None:
    """The first of *patterns* that covers *path*, or ``None``."""
    if not patterns:
        return None
    names = _spellings(path, tree)
    for pattern in patterns:
        is_absolute = os.path.isabs(pattern)
        for name in names:
            if os.path.isabs(name) == is_absolute and _pattern_regex(pattern).fullmatch(
                name
            ):
                return pattern
    return None


def _unit_path(unit: Any, tree: Path) -> str:
    """A unit's source as an absolute path; ``~`` is the redacted home prefix."""
    source = os.path.expanduser(str(unit.source))
    directory = os.path.expanduser(str(unit.directory or ""))
    base = directory if os.path.isabs(directory) else os.path.join(tree, directory)
    return os.path.join(base, source)


def exclude_compile_units(
    build: BuildEvidence,
    sources: Path | None,
    patterns: Sequence[str],
    extractors: list[ExtractorRecord],
) -> dict[str, Any]:
    """Drop the compile units *patterns* cover from *build*, and record it.

    Returns the narrowing for :data:`COVERAGE_KEY`; ``{}`` when there is no rule
    or nothing to apply it to. Build options only a dropped unit contributed go
    with it, so an excluded test's ``-std`` is not reported as the library's.
    """
    if not patterns or sources is None or not build.compile_units:
        return {}
    kept, dropped = [], []
    used: set[str] = set()
    for unit in build.compile_units:
        pattern = matching_pattern(_unit_path(unit, sources), sources, patterns)
        if pattern is None:
            kept.append(unit)
        else:
            used.add(pattern)
            dropped.append((unit, pattern))
    total = len(build.compile_units)
    units = {str(unit.source): pattern for unit, pattern in dropped}
    if dropped:
        gone = {
            (o.key, o.value) for o in derive_build_options([u for u, _ in dropped])
        } - {(o.key, o.value) for o in derive_build_options(kept)}
        build.compile_units = kept
        build.build_options = [
            o for o in build.build_options if (o.key, o.value) not in gone
        ]
    detail = f"sources.exclude dropped {len(dropped)} of {total} compile units"
    if units:
        named = list(units)[:_NAMED_UNITS]
        more = len(units) - len(named)
        detail += f": {', '.join(named)}" + (f" and {more} more" if more else "")
    unused = [p for p in patterns if p not in used]
    if unused:
        # Not a failure: the rule may cover a directory this version lacks, or
        # only headers. It is said, so a mistyped path is visible.
        detail += f"; no compile unit matches {', '.join(unused)}"
    extractors.append(
        ExtractorRecord(
            name=EXCLUDE_RECORD,
            status="ok" if kept else "partial",
            detail=detail,
        )
    )
    return {"patterns": list(patterns), "units": units}


def configured_public_header_roots(
    sources: Path | None,
    patterns: Sequence[str],
    exclude: Sequence[str],
    extractors: list[ExtractorRecord],
) -> tuple[str, ...]:
    """The public header files and directories ``sources.public_headers`` names.

    A directory stays one root unless ``sources.exclude`` covers a header below
    it; then its remaining headers are listed one by one. A pattern that names
    nothing is recorded, because the surface it was meant to define is missing.
    """
    if not patterns or sources is None or not sources.is_dir():
        return ()
    tree = os.path.abspath(sources)
    roots: dict[str, None] = {}
    empty: list[str] = []
    for pattern in patterns:
        found = [
            root
            for match in _expand(tree, pattern)
            for root in _public_roots_at(match, sources, exclude)
        ]
        roots.update(dict.fromkeys(_fold_into_directories(found, tree)))
        if not found:
            empty.append(pattern)
    detail = f"{len(roots)} public header root(s) from sources.public_headers"
    if empty:
        detail += f"; nothing in the source tree matches {', '.join(empty)}"
    extractors.append(
        ExtractorRecord(
            name=PUBLIC_HEADERS_RECORD,
            status="ok" if roots else "failed",
            detail=detail,
        )
    )
    return tuple(roots)


def _expand(tree: str, pattern: str) -> list[str]:
    """Existing paths *pattern* names: itself, or what the glob matches."""
    path = os.path.normpath(os.path.join(tree, pattern))
    if os.path.exists(path):
        return [path]
    matches = sorted(
        os.path.normpath(m)
        for m in glob.glob(os.path.join(glob.escape(tree), pattern), recursive=True)
    )
    # A glob names files that are not headers too, and with `**` every directory
    # above its own matches; a literal path was the user's own choice.
    return [
        m for m in matches if os.path.isdir(m) or _looks_like_public_header(Path(m))
    ]


def _public_roots_at(path: str, tree: Path, exclude: Sequence[str]) -> list[str]:
    if matching_pattern(path, tree, exclude) is not None:
        return []
    if not exclude or not os.path.isdir(path):
        return [path]
    headers = [
        os.path.join(folder, name)
        for folder, _dirs, names in sorted(os.walk(path))
        for name in sorted(names)
        if _looks_like_public_header(Path(name))
    ]
    kept = [h for h in headers if matching_pattern(h, tree, exclude) is None]
    return [path] if len(kept) == len(headers) else kept


def _fold_into_directories(found: list[str], tree: str) -> list[str]:
    """*found* with a directory standing for its files where it holds only them.

    Every declaration is tested against every file root, so a glob over a large
    include tree is worth folding. A directory that holds anything else is left
    alone: as a root it would make that file's declarations public too.
    """
    files = set(found)
    folded: dict[str, bool] = {}

    def holds_only_found(folder: str) -> bool:
        if folder not in folded:
            names = [
                os.path.join(at, name) for at, _, ns in os.walk(folder) for name in ns
            ]
            folded[folder] = bool(names) and files.issuperset(names)
        return folded[folder]

    out: dict[str, None] = {}
    for path in found:
        root = path
        while (parent := os.path.dirname(root)).startswith(tree + os.sep):
            if os.path.isdir(path) or not holds_only_found(parent):
                break
            root = parent
        out[root] = None
    return list(out)


def with_exclusion(surface: SourceAbiSurface | None, exclusion: dict[str, Any]) -> None:
    """Keep the narrowing on the surface it narrowed."""
    if surface is None or not exclusion:
        return
    for view in (surface, *surface.sycl_device_targets.values()):
        view.coverage[COVERAGE_KEY] = dict(exclusion)


def without_source_selection(config: Any) -> Any:
    """*config* for a pass that is not source collection.

    The L2 header parse takes its include directories and flags from the build's
    compile units; ``sources.exclude`` must not change how ``-H`` is parsed.
    """
    return dataclasses.replace(config, exclude=[], public_headers=[])
