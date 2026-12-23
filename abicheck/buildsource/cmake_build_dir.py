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

"""What a configured build directory says beyond its compile database.

``compile_commands.json`` lists compile commands only. The same directory may
also hold a CMake File API reply (which target owns each compile command, which
headers are public, which files the build generates) and a Ninja dependency log
(which objects read a generated file they do not depend on). This module folds
both into the L3 evidence collected from that directory.

Reading the reply is on-disk JSON. ``ninja -t missingdeps`` is a query of an
existing build and never runs a build step (ADR-028 D6).
"""

from __future__ import annotations

import posixpath
import re
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from ..deadline import PROBE_HANG_TIMEOUT_S, DeadlineExceeded, run_bounded
from .adapters.cmake_file_api import CMakeFileApiAdapter
from .build_evidence import BuildEvidence, CompileUnit, Target, TargetKind
from .model import ExtractorRecord
from .redaction import DEFAULT_REDACTION

if TYPE_CHECKING:
    from .source_abi import SourceAbiTu

__all__ = [
    "MISSING_DEPENDENCY",
    "enrich_from_build_dirs",
    "library_target",
    "request_file_api",
]

#: Prefix of the diagnostic each missing generated-file dependency leaves.
MISSING_DEPENDENCY = "ninja missingdeps: "

_QUERY_REL = Path(".cmake/api/v1/query/codemodel-v2")
_MISSING_DEP_RE = re.compile(r"^Missing dep: (?P<edge>.+)$", re.MULTILINE)
#: ``ninja -t missingdeps`` exits with this when it found one.
_MISSING_DEPS_FOUND = 3


def request_file_api(build_dir: Path) -> None:
    """Ask a CMake configure of *build_dir* to write its codemodel reply."""
    query = build_dir / _QUERY_REL
    try:
        query.parent.mkdir(parents=True, exist_ok=True)
        query.touch()
    except OSError:
        return  # The compile database alone is still usable evidence.


def enrich_from_build_dirs(
    merged: BuildEvidence,
    compile_db: Path,
    build_info: Path | None,
    extractors: list[ExtractorRecord],
) -> None:
    """Fold what the build directory of *compile_db* also says into *merged*.

    A project often links or copies the database to its source root, so the
    link target and an explicit *build_info* directory are looked at too. Only
    when *merged* has compile commands and no targets of its own: a
    build-info pack or a Bazel graph already states them.
    """
    if not merged.compile_units or merged.targets:
        return
    build_dirs = [compile_db.parent, compile_db.resolve().parent]
    if build_info is not None and build_info.is_dir():
        build_dirs.append(build_info)
    for build_dir in dict.fromkeys(build_dirs):
        found_targets = _fold_file_api(merged, build_dir, extractors)
        found_deps = _fold_missing_dependencies(merged, build_dir, extractors)
        if found_targets or found_deps:
            return


# -- CMake File API ----------------------------------------------------------


def _fold_file_api(
    merged: BuildEvidence, build_dir: Path, extractors: list[ExtractorRecord]
) -> bool:
    adapter = CMakeFileApiAdapter(build_dir)
    if not adapter.reply_dir.is_dir():
        return False
    try:
        reply = adapter.collect()
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        extractors.append(
            ExtractorRecord(
                name="cmake_file_api",
                status="failed",
                detail=f"unusable File API reply: {exc}",
            )
        )
        return False
    if not reply.targets:
        return False

    source_root, build_root = reply.source_root, reply.build_root
    # A utility target only orders the build. It ships nothing and a library
    # depending on it links nothing.
    libraries = [t for t in reply.targets if t.kind is not TargetKind.UNKNOWN]
    known = {t.id for t in libraries}
    dropped = {t.id for t in reply.targets} - known
    merged.targets.extend(
        replace(
            target,
            source_files=_rooted(target.source_files, source_root),
            public_headers=_rooted(target.public_headers, source_root),
            private_headers=_rooted(target.private_headers, source_root),
            outputs=_rooted(target.outputs, build_root),
            dependencies=[d for d in target.dependencies if d not in dropped],
        )
        for target in libraries
    )
    merged.generated_files = sorted(
        {*merged.generated_files, *_rooted(reply.generated_files, source_root)}
    )
    merged.generators.extend(reply.generators)
    merged.source_root = merged.source_root or source_root
    merged.build_root = merged.build_root or build_root
    attached = _attach_targets(merged.compile_units, merged.targets)
    extractors.append(
        ExtractorRecord(
            name="cmake_file_api",
            status="ok",
            inputs=[DEFAULT_REDACTION.path(str(adapter.reply_dir))],
            detail=(
                f"{len(libraries)} target(s), {attached} of "
                f"{len(merged.compile_units)} compile unit(s) attributed, "
                f"{len(reply.generated_files)} generated file(s)"
            ),
        )
    )
    return True


def _rooted(paths: Iterable[str], root: str) -> list[str]:
    """*paths* spelled the way the compile database spells them: absolute."""
    return [_project_path(root, p) for p in paths]


def _project_path(root: str, path: str) -> str:
    """*path* under *root*, unless it is already absolute.

    ``posixpath.join`` alone takes ``~/src/a.cpp``, a home directory after
    redaction, and ``C:/src/a.cpp`` for relative paths.
    """
    if not (path.startswith("~/") or PureWindowsPath(path).drive):
        path = posixpath.join(root, path)
    return posixpath.normpath(path)


def _attach_targets(units: Iterable[CompileUnit], targets: list[Target]) -> int:
    """Name the owning target on each compile unit; return how many got one.

    One source may be compiled into several targets (a shared and a static
    flavor). CMake puts each target's objects under ``<target>.dir``, which
    tells them apart; a unit that stays ambiguous keeps no target.
    """
    owners: dict[str, list[Target]] = {}
    for target in targets:
        for source in target.source_files:
            owners.setdefault(source, []).append(target)
    attached = 0
    for unit in units:
        source = _project_path(unit.directory, unit.source)
        candidates = owners.get(source, [])
        if len(candidates) > 1:
            segments = _object_path(unit).split("/")
            candidates = [t for t in candidates if f"{t.name}.dir" in segments]
        if len(candidates) == 1 and not unit.target_id:
            unit.target_id = candidates[0].id
        attached += bool(unit.target_id)
    return attached


def _object_path(unit: CompileUnit) -> str:
    if unit.output:
        return unit.output.replace("\\", "/")
    for flag, value in zip(unit.argv, unit.argv[1:], strict=False):
        if flag == "-o":
            return value.replace("\\", "/")
    return ""


def library_target(build: BuildEvidence, tus: Iterable[SourceAbiTu]) -> str:
    """The one target the compared library is, among those its sources name.

    ``""`` when several could be: attributing exports to the wrong target
    would be worse than attributing them to none.
    """
    present = {tu.target_id for tu in tus if tu.target_id}
    if len(present) > 1:
        shared = {t.id for t in build.targets if t.kind is TargetKind.SHARED_LIBRARY}
        present &= shared
    return next(iter(present)) if len(present) == 1 else ""


# -- Ninja dependency log ----------------------------------------------------


def _fold_missing_dependencies(
    merged: BuildEvidence, build_dir: Path, extractors: list[ExtractorRecord]
) -> bool:
    """Record each generated file an object reads without depending on it.

    The dependency log exists only after a build, so a directory that was
    configured and never built says nothing and is not asked.
    """
    if (
        not (build_dir / "build.ninja").is_file()
        or not (build_dir / ".ninja_deps").is_file()
    ):
        return False
    ninja = shutil.which("ninja")
    if ninja is None:
        return False
    try:
        proc = run_bounded(
            [ninja, "-C", str(build_dir), "-t", "missingdeps"],
            capture_output=True,
            text=True,
            timeout=PROBE_HANG_TIMEOUT_S,
        )
    except (DeadlineExceeded, OSError, subprocess.SubprocessError) as exc:
        extractors.append(
            ExtractorRecord(name="ninja_missingdeps", status="failed", detail=str(exc))
        )
        return False
    if proc.returncode not in (0, _MISSING_DEPS_FOUND):
        # Ninja before 1.11 has no such tool.
        extractors.append(
            ExtractorRecord(
                name="ninja_missingdeps",
                status="skipped",
                detail=f"ninja -t missingdeps exited {proc.returncode}",
            )
        )
        return False
    edges = sorted(set(_MISSING_DEP_RE.findall(proc.stdout)))
    merged.diagnostics.extend(
        MISSING_DEPENDENCY + DEFAULT_REDACTION.path(edge) for edge in edges
    )
    extractors.append(
        ExtractorRecord(
            name="ninja_missingdeps",
            status="ok",
            detail=f"{len(edges)} missing generated-file dependencies",
        )
    )
    return True
