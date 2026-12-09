# SPDX-License-Identifier: Apache-2.0
"""Detached graph section of a shared client baseline."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import IncompatibleSnapshotSchemaError, SnapshotError
from .acyclic_json import gc_paused
from .bundle_archive import BundleArchiveReader, BundleArchiveWriter
from .bundle_facts_validation import load_bundle_facts_blob_json
from .dto import GRAPH_SECTION_KIND, SECTION_SCHEMA_VERSIONS

_GRAPH_REF = "client_baseline_graph"
_GRAPH_VERSION = SECTION_SCHEMA_VERSIONS[GRAPH_SECTION_KIND]
_GRAPH_HEADER = {
    "section_kind": GRAPH_SECTION_KIND,
    "section_schema_version": _GRAPH_VERSION,
}


class DeferredGraphSection(dict[str, Any]):
    """Ordinary section header with its payload read only by the graph decoder."""

    def __init__(
        self, header: dict[str, Any], load: Callable[[], dict[str, Any]]
    ) -> None:
        super().__init__(header, payload={})
        self.load = load


def detach_graph(document: dict[str, Any], writer: BundleArchiveWriter) -> int:
    """Replace a plain, current graph section with a content-addressed reference."""
    sections = document.get("sections")
    if not isinstance(sections, dict):
        return 0
    section = sections.get(GRAPH_SECTION_KIND)
    if (
        not isinstance(section, dict)
        or set(section) != {*_GRAPH_HEADER, "payload"}
        or type(section["section_schema_version"]) is not int
        or any(section[key] != value for key, value in _GRAPH_HEADER.items())
        or not isinstance(section["payload"], dict)
        or set(section["payload"]) != {"surface_graph"}
        or section["payload"]["surface_graph"] is None
    ):
        return 0
    graph = json.dumps(section["payload"], separators=(",", ":")).encode("ascii")
    size = len(graph)
    sections[GRAPH_SECTION_KIND] = {
        **_GRAPH_HEADER,
        _GRAPH_REF: [writer.put_blob(graph), size],
    }
    return size


def restore_graph_reference(
    document: dict[str, Any],
    path: str | Path,
    *,
    remaining_bytes: int,
    max_json_object_nodes: int,
) -> int:
    """Install a lazy section and return its declared size for budget accounting."""
    sections = document.get("sections")
    section = sections.get(GRAPH_SECTION_KIND) if isinstance(sections, dict) else None
    if not isinstance(section, dict) or _GRAPH_REF not in section:
        return 0
    ref = section[_GRAPH_REF]
    version = section.get("section_schema_version")
    if (
        set(section) != {*_GRAPH_HEADER, _GRAPH_REF}
        or section.get("section_kind") != GRAPH_SECTION_KIND
        or type(version) is not int
        or version <= 0
        or not isinstance(ref, list)
        or len(ref) != 2
        or not isinstance(ref[0], str)
        or len(ref[0]) != 64
        or any(c not in "0123456789abcdef" for c in ref[0])
        or type(ref[1]) is not int
        or not 0 < ref[1] <= remaining_bytes
    ):
        raise SnapshotError(f"{path}: invalid detached graph reference or size")
    if version > _GRAPH_VERSION:
        raise IncompatibleSnapshotSchemaError(
            f"{path}: upgrade abicheck to read detached graph section version {version}"
        )
    header = {**_GRAPH_HEADER, "section_schema_version": version}
    digest = ref[0]
    size: int = ref[1]
    source = Path(path).absolute()

    def load() -> dict[str, Any]:
        # The owning G40 reader may already be closed, or comparison may
        # run in a forked worker. The digest pins the bytes across reopen.
        with BundleArchiveReader.open(source) as reader:
            raw = reader.read_blob(digest, max_decoded_bytes=size)
        if len(raw) != size:
            raise SnapshotError(f"{source}: detached graph has an unexpected size")
        with gc_paused():
            payload = load_bundle_facts_blob_json(
                raw,
                max_json_object_nodes=max_json_object_nodes,
                path=source,
                description="detached graph",
            )
        if not isinstance(payload, dict) or set(payload) != {"surface_graph"}:
            raise SnapshotError(f"{source}: detached graph has an invalid payload")
        return {**header, "payload": payload}

    assert isinstance(sections, dict)
    sections[GRAPH_SECTION_KIND] = DeferredGraphSection(header, load)
    return size
