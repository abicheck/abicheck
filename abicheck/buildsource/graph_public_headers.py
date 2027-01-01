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

"""The public headers a build declares, compared by project path.

A header node's label is the path the build used, which names the checkout it
was built in. Two sides are usually built in two directories, so every
comparison here goes by the path inside the project instead: the source graph
records it on the node as :data:`PROJECT_PATH_ATTR` when the build states its
roots. A graph without it falls back to the label.
"""

from __future__ import annotations

import posixpath
from typing import TYPE_CHECKING

from ..model.source_graph_query import kind_map
from ..model.vocabulary import ScopeOrigin
from .redaction import DEFAULT_REDACTION

if TYPE_CHECKING:
    from ..model.source_graph import SourceGraphSummary
    from .build_evidence import BuildEvidence

__all__ = [
    "PROJECT_PATH_ATTR",
    "compiled_public_headers",
    "generated_public_headers",
    "project_path_attrs",
    "public_decls",
]

PROJECT_PATH_ATTR = "project_path"


def project_path_attrs(build: BuildEvidence, path: str) -> dict[str, str]:
    """The node attribute naming *path* inside the project, ``{}`` outside it.

    The build directory goes first: it often lies inside the source tree, and
    its name is not part of the project.
    """
    for root, prefix in ((build.build_root, "build:"), (build.source_root, "")):
        if root and path.startswith(root.rstrip("/") + "/"):
            return {PROJECT_PATH_ATTR: prefix + path[len(root.rstrip("/")) + 1 :]}
    return {}


def _file_key(label: str) -> str:
    return posixpath.normpath(DEFAULT_REDACTION.path(label.replace("\\", "/")))


def _public_headers(graph: SourceGraphSummary, *kinds: str) -> dict[str, str]:
    """``{file: project path}`` of each header a target declares public."""
    declared = {e.dst for e in graph.edges if e.kind == "TARGET_HAS_PUBLIC_HEADER"}
    return {
        _file_key(n.label): str(n.attrs.get(PROJECT_PATH_ATTR) or n.label)
        for n in graph.nodes
        if n.id in declared and (not kinds or n.kind in kinds)
    }


def generated_public_headers(graph: SourceGraphSummary) -> set[str]:
    """Project paths of the build-generated files a target declares public."""
    return set(_public_headers(graph, "generated_file").values())


def compiled_public_headers(graph: SourceGraphSummary) -> set[str]:
    """Project paths of the public headers some compile unit included.

    Empty when no include edges were collected.
    """
    included = {e.dst for e in graph.edges if e.kind == "COMPILE_UNIT_INCLUDES_FILE"}
    if not included:
        return set()
    files = {_file_key(n.label) for n in graph.nodes if n.id in included}
    return {path for file, path in _public_headers(graph).items() if file in files}


def public_decls(graph: SourceGraphSummary) -> set[str]:
    """``source_decl`` ids reachable from a public header (``SOURCE_DECLARES``).

    A toolchain header is no part of the library's public headers, and whether
    its functions are recorded depends on the extractor's dependency scoping.
    """
    kinds = kind_map(graph)
    toolchain = {
        n.id
        for n in graph.nodes
        if n.attrs.get("visibility") == ScopeOrigin.SYSTEM_HEADER.value
    }
    return {
        e.dst
        for e in graph.edges
        if e.kind == "SOURCE_DECLARES"
        and e.src not in toolchain
        and kinds.get(e.src) == "header"
        and kinds.get(e.dst) == "source_decl"
    }
