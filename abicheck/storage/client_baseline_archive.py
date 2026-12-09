# SPDX-License-Identifier: Apache-2.0
"""Transport several G40 client baselines with shared compressed sections.

Each profile records a G40 manifest. A recipe maps a logical G40 blob
digest to the ordered hashes of its individually compressed fragments.
Selecting a profile concatenates those zstd frames inside a regular G40
ZIP. The existing comparison reader validates and decodes that stream.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from zipfile import ZIP_STORED, ZipFile

from ..errors import SnapshotError
from .bundle_archive import (
    DEFAULT_MAX_BLOB_BYTES,
    DEFAULT_MAX_MANIFEST_BYTES,
    DEFAULT_MAX_MANIFEST_JSON_CONTAINER_NODES,
    MANIFEST_MEMBER,
    BundleArchiveReader,
    BundleArchiveWriter,
    _blob_member_name,
)
from .bundle_archive_json_guard import bounded_encode_utf8
from .bundle_facts_archive import (
    BUNDLE_ARCHIVE_SCHEMA_VERSION,
    DEFAULT_MAX_BUNDLE_DECODED_BYTES,
    DEFAULT_MAX_LIBRARY_COUNT,
)
from .bundle_facts_validation import (
    check_bundle_facts_json_budget,
    load_bundle_facts_blob_json,
    require_int_schema_version,
    validate_bundle_archive_artifact_type,
)
from .zip_member import deterministic_zipinfo

CLIENT_BASELINE_ARCHIVE_TYPE = "abicheck.client-baselines"
CLIENT_BASELINE_ARCHIVE_VERSION = 1
DEFAULT_PACK_JSON_NODES = 25_000_000
_PROFILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_METADATA_BLOBS = ("manifest_blob", "public_surface_blob")


def _hash(value: object) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise SnapshotError(f"Invalid baseline object digest {value!r}")
    return value


def _library_blobs(manifest: dict[str, Any], path: Path) -> dict[str, str]:
    validate_bundle_archive_artifact_type(manifest, path=path)
    version = require_int_schema_version(
        manifest.get("schema_version"), field="schema_version", path=path
    )
    if version != BUNDLE_ARCHIVE_SCHEMA_VERSION:
        raise SnapshotError(f"{path}: unsupported bundle archive version {version}")
    blobs = manifest.get("library_blobs")
    if not isinstance(blobs, dict) or len(blobs) > DEFAULT_MAX_LIBRARY_COUNT:
        raise SnapshotError(f"{path}: expected a bounded library_blobs mapping")
    return {name: _hash(digest) for name, digest in blobs.items()}


def _compact(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def _fragments(document: dict[str, Any], raw: bytes) -> Iterator[bytes]:
    sections = document.get("sections")
    if not isinstance(sections, dict):
        yield raw
        return
    header = _compact(
        {key: value for key, value in document.items() if key != "sections"}
    )
    yield header[:-1] + (b"," if len(header) > 2 else b"") + b'"sections":{'
    for index, (name, section) in enumerate(sections.items()):
        yield (b"," if index else b"") + _compact(name) + b":"
        yield _compact(section)
    yield b"}}"


def _pack_profile(
    source: Path,
    writer: BundleArchiveWriter,
    recipes: dict[str, tuple[str, ...]],
    translated: dict[str, tuple[str, int]],
    max_json_nodes: int,
) -> dict[str, Any]:
    budget = DEFAULT_MAX_BUNDLE_DECODED_BYTES
    packed_size = 0
    with BundleArchiveReader.open(source) as reader:
        manifest = reader.read_manifest()
        libraries = _library_blobs(manifest, source)
        for name, digest in libraries.items():
            raw = reader.read_blob(digest, max_decoded_bytes=budget)
            budget -= len(raw)
            cached = translated.get(digest)
            if cached is None:
                document = load_bundle_facts_blob_json(
                    raw,
                    max_json_object_nodes=max_json_nodes,
                    path=source,
                    description=name,
                )
                if not isinstance(document, dict):
                    raise SnapshotError(
                        f"{source}: library {name!r} must hold a snapshot object"
                    )
                logical = hashlib.sha256()
                frames = []
                size = 0
                for part in _fragments(document, raw):
                    logical.update(part)
                    frames.append(writer.put_blob(part))
                    size += len(part)
                del document, part
                result = logical.hexdigest()
                recipes.setdefault(result, tuple(frames))
                cached = translated[digest] = result, size
            libraries[name] = cached[0]
            packed_size += cached[1]
            del raw
        for field in _METADATA_BLOBS:
            value = manifest.get(field)
            if value is not None:
                raw = reader.read_blob(_hash(value), max_decoded_bytes=budget)
                budget -= len(raw)
                packed_size += len(raw)
                recipes.setdefault(value, (writer.put_blob(raw),))
    if packed_size > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
        raise SnapshotError(f"{source}: packed baseline exceeds the decoded-size limit")
    return {**manifest, "library_blobs": libraries}


def pack_client_baselines(
    output: Path,
    sources: Sequence[Path],
    *,
    max_json_nodes: int = DEFAULT_PACK_JSON_NODES,
) -> None:
    """Publish one shared archive. Each input filename is its profile key."""
    names = [path.name for path in sources]
    if (
        not names
        or len(set(names)) != len(names)
        or any(not _PROFILE_NAME.fullmatch(name) for name in names)
    ):
        raise SnapshotError("Baseline profile filenames must be distinct and portable")
    if output.resolve() in {source.resolve() for source in sources}:
        raise SnapshotError("Baseline output must be separate from its inputs")
    recipes: dict[str, tuple[str, ...]] = {}
    translated: dict[str, tuple[str, int]] = {}
    with BundleArchiveWriter(output) as writer:
        profiles = {
            source.name: _pack_profile(
                source, writer, recipes, translated, max_json_nodes
            )
            for source in sorted(sources, key=lambda path: path.name)
        }
        index = {
            "artifact_type": CLIENT_BASELINE_ARCHIVE_TYPE,
            "schema_version": CLIENT_BASELINE_ARCHIVE_VERSION,
            "profiles": profiles,
            "recipes": recipes,
        }
        encoded = bounded_encode_utf8(index, DEFAULT_MAX_MANIFEST_BYTES)
        if encoded is None:
            raise SnapshotError(
                f"{output}: client baseline index exceeds the size limit"
            )
        check_bundle_facts_json_budget(
            encoded,
            DEFAULT_MAX_MANIFEST_JSON_CONTAINER_NODES,
            path=output,
            description="client baseline index",
        )
        writer.write_manifest(index)


def stage_client_baseline(
    reader: BundleArchiveReader, source: Path, profile: str, destination: Path
) -> None:
    """Stage only *profile* in a private directory without inflating its frames."""
    index = reader.read_manifest()
    if index.get("artifact_type") != CLIENT_BASELINE_ARCHIVE_TYPE:
        raise SnapshotError(f"Expected a single file named {profile!r} in {source}")
    version = require_int_schema_version(
        index.get("schema_version"), field="schema_version", path=source
    )
    if version != CLIENT_BASELINE_ARCHIVE_VERSION:
        raise SnapshotError(
            f"{source}: unsupported client baseline archive version {version}"
        )
    profiles = index.get("profiles")
    recipes = index.get("recipes")
    if not isinstance(profiles, dict) or not isinstance(recipes, dict):
        raise SnapshotError(f"{source}: invalid client baseline index")
    manifest = profiles.get(profile)
    if not isinstance(manifest, dict):
        raise SnapshotError(f"{source}: no baseline profile named {profile!r}")
    blobs = set(_library_blobs(manifest, source).values())
    blobs.update(
        _hash(manifest[field])
        for field in _METADATA_BLOBS
        if manifest.get(field) is not None
    )
    plans = {}
    for digest in sorted(blobs):
        frames = recipes.get(digest)
        if not isinstance(frames, list) or not frames:
            raise SnapshotError(f"{source}: missing baseline recipe for {digest}")
        plans[digest] = [_hash(frame) for frame in frames]
    budget = DEFAULT_MAX_BLOB_BYTES
    with ZipFile(destination, "x", compression=ZIP_STORED) as staged:
        staged.writestr(deterministic_zipinfo(MANIFEST_MEMBER), _compact(manifest))
        for digest, frames in plans.items():
            with staged.open(
                deterministic_zipinfo(_blob_member_name(digest)), "w"
            ) as blob:
                for frame in frames:
                    stored = reader.read_stored_blob(frame, max_bytes=budget)
                    budget -= len(stored)
                    blob.write(stored)
