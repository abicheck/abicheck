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

"""Which build system abicheck's own query is run against.

``build.system`` in ``.abicheck.yml`` decides it; ``auto`` (the default) reads
the marker files at the source root. The setting exists for a tree that carries
more than one build system (ADR-032's amendment names oneDAL's Make *and*
Bazel), where detection order would pick one silently. A stated system is
therefore never replaced by a detected one: when it cannot be queried, the run
says so and collects no build evidence through the query.

It selects the *query*. A ``compile_commands.json`` that already exists, a
``build.query`` command and ``--build-info`` all come first, whichever tool
wrote them.
"""

from __future__ import annotations

from pathlib import Path

from .model import ExtractorRecord

#: Marker files at the source root, in detection order: a CMake project often
#: ships a convenience Makefile, so CMake wins over Make (likewise Meson).
BUILD_SYSTEM_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("cmake", ("CMakeLists.txt",)),
    ("bazel", ("MODULE.bazel", "WORKSPACE.bazel", "WORKSPACE")),
    ("meson", ("meson.build",)),
    ("make", ("GNUmakefile", "makefile", "Makefile")),
)

#: ``build.system`` spellings that leave the choice to detection.
_AUTO = frozenset({"", "auto"})


def detect_build_system(sources: Path | None) -> str:
    """Return ``"cmake"``/``"bazel"``/``"meson"``/``"make"`` for *sources*, else ``""``.

    Pure: inspects only the presence of marker files at the tree root.
    """
    if sources is None or not sources.is_dir():
        return ""
    for system, markers in BUILD_SYSTEM_MARKERS:
        if any((sources / m).is_file() for m in markers):
            return system
    return ""


def choose_build_system(
    stated: str, sources: Path | None, extractors: list[ExtractorRecord]
) -> str:
    """The build system to query: *stated*, or the detected one for ``auto``.

    ``""`` means no query runs. For a stated system that is always recorded in
    *extractors* with the reason, because the user asked for it by name.
    """
    wanted = stated.strip().lower()
    if wanted in _AUTO:
        return detect_build_system(sources)
    if sources is None or not sources.is_dir():
        return ""  # nothing to query in; the caller reports the missing tree
    markers = dict(BUILD_SYSTEM_MARKERS).get(wanted)
    if markers is None:
        status, detail = (
            "skipped",
            f"build.system is {stated!r}, which abicheck has no query for (it "
            f"queries {', '.join(s for s, _ in BUILD_SYSTEM_MARKERS)}); name its "
            "compile_commands.json with build.compile_db or --build-info",
        )
    elif not any((sources / m).is_file() for m in markers):
        status, detail = (
            "failed",
            f"build.system is {stated!r}, but the source root has no "
            f"{' or '.join(markers)}; no other build system was tried",
        )
    else:
        return wanted
    extractors.append(
        ExtractorRecord(name="build_query_auto", status=status, detail=detail)
    )
    return ""
