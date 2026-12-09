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

"""G40's content-addressed zip archive format for ``BundleFacts`` -- the
``BundleFacts`` <-> blobs glue (ADR-061 gap E: moved out of the flat
``bundle_facts.py``, which conflated this persistence format with the
``BundleFacts`` value type itself and its capture/comparison orchestration).

This module takes ``snapshot_to_dict``/``snapshot_from_dict`` as
*parameters* rather than importing them from ``serialization.py``: that
module's own ``bundle_facts_to_dict``/``bundle_facts_from_dict``/
``load_bundle_facts``/``save_bundle_facts`` wrappers resolve
``storage.bundle_facts_codec`` (the sibling module that actually needs
those two names) dynamically, specifically to avoid a real
``serialization.py <-> storage.bundle_facts_codec`` cycle
(``storage.bundle_facts_codec``'s own module docstring has the full
reasoning) -- this module keeps the same injection shape its own callers
(``storage.bundle_facts_codec.save_bundle_facts``/``load_bundle_facts``)
already use, rather than duplicating that cycle-avoidance decision a second
way for no behavioral difference.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..model import AbiSnapshot
from ..model.bundle_facts import (
    BUNDLE_FACTS_SCHEMA_VERSION,
    DEFAULT_MAX_JSON_OBJECT_NODES,
    DEFAULT_VARIANT_FINGERPRINT,
    BundleFacts,
    document_schema_version,
)
from ..model.release_surface import ReleasePublicSurface
from .acyclic_json import gc_paused
from .bundle_facts_validation import (
    BUNDLE_ARCHIVE_ARTIFACT_TYPE,
    load_bundle_facts_blob_json,
    require_degraded_marker_version,
    require_int_schema_version,
    require_public_surface_marker_version,
    validate_bundle_archive_artifact_type,
    validated_alias_map,
    validated_degraded_members,
    validated_filename_map,
    validated_inventory_complete,
    validated_variant_fingerprint,
)
from .bundle_member_carriers import require_sectioned_member_version
from .canonical import owned_input
from .closure_marking import json_text_may_hold_marker, markers_absent_from_source
from .snapshot_codec import eager_section_decode

if TYPE_CHECKING:
    from ..snapshot_io import SnapshotWriteResult
    from .bundle_facts_spool import BlobSpool, SpooledBlob

#: Schema version for G40's content-addressed archive *container* --
#: independent of `BUNDLE_FACTS_SCHEMA_VERSION` (the container's own
#: manifest shape vs. the `BundleFacts` shape it encodes), for the same
#: reason that field is independent of `AbiSnapshot.SCHEMA_VERSION`.
BUNDLE_ARCHIVE_SCHEMA_VERSION = 1

#: Aggregate decoded-size cap for a whole read_bundle_facts_archive() load
#: -- same 1 GiB value as `snapshot_io.DEFAULT_MAX_DECODED_BYTES`. A crafted
#: archive with many individually-valid blobs (or many library names
#: referencing one large blob) could otherwise amplify past `read_blob`'s
#: own per-call `max_decoded_bytes` across the whole load (Codex review).
DEFAULT_MAX_BUNDLE_DECODED_BYTES = 1024 * 1024 * 1024

#: Hard cap on the number of `library_blobs` entries one archive manifest
#: may name -- independent of any byte-size cap (a shared blob's decoded
#: bytes are charged once, but each name sharing it still materializes its
#: own AbiSnapshot object graph). No real bundle approaches this.
DEFAULT_MAX_LIBRARY_COUNT = 20_000


def maybe_write_bundle_facts_archive(
    facts: BundleFacts,
    path: str | Path,
    format: str,
    *,
    snapshot_to_dict: Callable[[AbiSnapshot], dict[str, Any]],
) -> SnapshotWriteResult | None:
    """``storage.bundle_facts_codec.save_bundle_facts``'s ``format=``
    dispatch: returns a real result for ``format="archive"``, ``None`` for
    ``format="json"`` (fall through to plain-JSON), raises otherwise.
    *snapshot_to_dict* is ``serialization.snapshot_to_dict``, passed in --
    see the module-level comment above."""
    if format == "archive":
        return write_bundle_facts_archive(
            facts, path, snapshot_to_dict=snapshot_to_dict
        )
    if format != "json":
        raise ValueError(f"save_bundle_facts: unknown format {format!r}")
    return None


def maybe_read_bundle_facts_archive(
    path: str | Path,
    format: str,
    *,
    snapshot_from_dict: Callable[[dict[str, Any]], AbiSnapshot],
    max_json_object_nodes: int = DEFAULT_MAX_JSON_OBJECT_NODES,
) -> BundleFacts | None:
    """``storage.bundle_facts_codec.load_bundle_facts``'s ``format=``
    dispatch: ``"auto"`` sniffs *path*'s own bytes; returns a real result
    whenever the resolved format is ``"archive"``, ``None`` for ``"json"``
    (fall through to plain-JSON), and raises for anything else.
    *snapshot_from_dict* is ``serialization.snapshot_from_dict``, passed in
    -- see the module-level comment above; *max_json_object_nodes* is
    forwarded to :func:`read_bundle_facts_archive`. The sniff and the
    follow-up archive parse share one fd, else a concurrent atomic
    replacement between two separate opens could swap in a different
    generation (Codex review)."""
    from .bundle_archive import open_regular_file_for_format_sniff

    fp = None
    if format == "auto":
        fp, resolved = open_regular_file_for_format_sniff(path)
    else:
        resolved = format
    if resolved == "archive":
        return read_bundle_facts_archive(
            path,
            snapshot_from_dict=snapshot_from_dict,
            _fp=fp,
            max_json_object_nodes=max_json_object_nodes,
        )
    # Known residual gap: for "json", *fp* is closed rather than handed to
    # `read_snapshot_text(path)`'s own open, so the sniff-then-reopen race
    # closed above still applies here -- needs a new param on a `no_growth` module.
    if fp is not None:
        fp.close()
    if resolved != "json":
        raise ValueError(f"load_bundle_facts: unknown format {resolved!r}")
    return None


def write_bundle_facts_archive(
    facts: BundleFacts,
    path: str | Path,
    *,
    snapshot_to_dict: Callable[[AbiSnapshot], dict[str, Any]],
) -> SnapshotWriteResult:
    """Write *facts* as a G40 content-addressed zip archive at *path*.

    Deduplication is whole-per-library-snapshot granularity (see the G40
    plan's own scope note): two libraries whose entire serialized
    ``AbiSnapshot`` is byte-identical share one blob, via
    ``BundleArchiveWriter.put_blob``'s own hash-addressed dedup.

    Encodes every member into a :class:`~abicheck.storage.bundle_facts_spool.
    BlobSpool`, then hands the spool to :func:`assemble_bundle_facts_archive`
    -- the same assembly ``--bundle-facts-out`` uses for members it spooled
    as each comparison finished."""
    from ..errors import SnapshotError
    from .bundle_archive_json_guard import bounded_encode_utf8
    from .bundle_facts_spool import BlobSpool
    from .bundle_member_carriers import encode_bundle_member

    p = Path(path)
    # (a) Library-name-count cap, checked first, else many names sharing
    # one large snapshot would serialize it once per name.
    _refuse_library_count(p, len(facts.per_library_snapshots))
    library_blobs: dict[str, SpooledBlob] = {}
    decoded_size_bytes = 0
    # Keyed by id(snap): many names can share one AbiSnapshot object, and
    # re-serializing it per name is unbounded work content dedup doesn't
    # prevent. Safe: every snap stays referenced for the loop's duration.
    serialized_by_identity: dict[int, SpooledBlob] = {}
    # The payloads go to the spool's directory as they are produced and only
    # their (hash, length) handles stay resident -- never every distinct
    # payload's bytes at once, on top of the N model objects the caller
    # still holds. Nothing in the pre-write validation needs the bytes.
    with BlobSpool() as spool:
        for name, snap in sorted(facts.per_library_snapshots.items()):
            blob = serialized_by_identity.get(id(snap))
            if blob is None:
                # ADR-062 D14/D15: the sectioned document when the flat one
                # would lose the member's carriers (`bundle_member_carriers`).
                member, sectioned = encode_bundle_member(
                    snap, flat_encode=snapshot_to_dict
                )
                # Streamed against the *remaining* allowance -- json.dumps()+
                # .encode() would fully materialize an oversized copy first.
                remaining = max(
                    DEFAULT_MAX_BUNDLE_DECODED_BYTES - decoded_size_bytes, 0
                )
                encoded = bounded_encode_utf8(member, remaining)
                del member
                if encoded is None:
                    raise SnapshotError(_oversized_bundle_message(p))
                blob = spool.put_bytes(encoded, sectioned=sectioned)
                serialized_by_identity[id(snap)] = blob
                del encoded
            # Charged here too: distinct AbiSnapshot objects serializing
            # identically still each cost a real serialization before their
            # shared hash is known -- agrees with reader_charged_bytes below.
            decoded_size_bytes += blob.length
            if decoded_size_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
                raise SnapshotError(_oversized_bundle_message(p))
            library_blobs[name] = blob
        return assemble_bundle_facts_archive(p, facts, library_blobs, spool)


def _refuse_library_count(p: Path, count: int) -> None:
    from ..errors import SnapshotError

    if count > DEFAULT_MAX_LIBRARY_COUNT:
        raise SnapshotError(
            f"{p}: writing this bundle's {count} "
            f"library names would exceed the {DEFAULT_MAX_LIBRARY_COUNT} "
            "name safety limit read_bundle_facts_archive() enforces on "
            "load -- refusing to write an archive that could not be "
            "reopened."
        )


def _oversized_bundle_message(p: Path) -> str:
    return (
        f"{p}: writing this bundle's content already exceeds the "
        f"{DEFAULT_MAX_BUNDLE_DECODED_BYTES} byte aggregate safety "
        "limit read_bundle_facts_archive() enforces on load, once "
        "every duplicate library name's own copy is counted -- "
        "refusing to write an archive that could not be reopened."
    )


def assemble_bundle_facts_archive(
    path: str | Path,
    facts: BundleFacts,
    library_blobs: Mapping[str, SpooledBlob],
    spool: BlobSpool,
) -> SnapshotWriteResult:
    """Write the G40 archive for *facts* whose member payloads are already in
    *spool*: *library_blobs* maps each library name to its blob, and
    ``facts.per_library_snapshots`` is not read.

    Every cap the reader enforces is checked *before*
    ``BundleArchiveWriter`` opens. Blobs are written sorted by content hash
    and the manifest last, so the archive's bytes are a function of content
    alone -- never of the order the members were spooled in."""
    import json as _json
    from collections import Counter

    from ..errors import SnapshotError
    from ..snapshot_io import SnapshotCompression, SnapshotWriteResult
    from .bundle_archive import (
        DEFAULT_MAX_MANIFEST_BYTES,
        MAX_ARCHIVE_MEMBERS,
        BundleArchiveWriter,
    )
    from .bundle_archive_json_guard import (
        bounded_encode_utf8,
        oversized_raw_string,
    )

    p = Path(path)
    _refuse_library_count(p, len(library_blobs))
    decoded_size_bytes = sum(blob.length for blob in library_blobs.values())
    if decoded_size_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
        raise SnapshotError(_oversized_bundle_message(p))
    # Content hash -> its spooled blob: compact metadata, never the bytes.
    unique_blobs: dict[str, SpooledBlob] = {
        blob.sha256: blob for blob in library_blobs.values()
    }
    manifest_blob = None
    if facts.manifest is not None:
        from ..bundle_manifest import manifest_to_dict

        # Streamed the same way the per-snapshot encode is.
        remaining = max(DEFAULT_MAX_BUNDLE_DECODED_BYTES - decoded_size_bytes, 0)
        encoded_manifest = bounded_encode_utf8(
            manifest_to_dict(facts.manifest), remaining
        )
        if encoded_manifest is None:
            raise SnapshotError(_oversized_bundle_message(p))
        decoded_size_bytes += len(encoded_manifest)
        spooled = spool.put_bytes(encoded_manifest)
        manifest_blob = spooled.sha256
        unique_blobs.setdefault(manifest_blob, spooled)
        del encoded_manifest

    public_surface_blob = None
    if facts.public_surface is not None:
        # A blob, not an inline manifest key: `container_manifest` is
        # capped at DEFAULT_MAX_MANIFEST_BYTES, and this block grows
        # with the product's whole public surface -- one record per
        # obligation plus every declared symbol and type name. A large
        # release would therefore have raised `SnapshotError` and
        # written no archive at all, which is exactly the scale this
        # block exists to serve (CodeRabbit review). Streamed and
        # charged the same way `manifest_blob` above is.
        remaining = max(DEFAULT_MAX_BUNDLE_DECODED_BYTES - decoded_size_bytes, 0)
        encoded_surface = bounded_encode_utf8(facts.public_surface.to_dict(), remaining)
        if encoded_surface is None:
            raise SnapshotError(_oversized_bundle_message(p))
        decoded_size_bytes += len(encoded_surface)
        spooled = spool.put_bytes(encoded_surface)
        public_surface_blob = spooled.sha256
        unique_blobs.setdefault(public_surface_blob, spooled)
        del encoded_surface

    # (a) Member-count cap: one member per *distinct* blob hash, plus one
    # for `manifest.json`.
    if len(unique_blobs) + 1 > MAX_ARCHIVE_MEMBERS:
        raise SnapshotError(
            f"{p}: writing this bundle's {len(unique_blobs)} distinct "
            f"blobs would produce more than {MAX_ARCHIVE_MEMBERS} zip "
            "members (the reader's own safety limit) -- refusing to write "
            "an archive that could not be reopened."
        )
    # (b) Aggregate decoded-byte cap, mirroring read_bundle_facts_archive():
    # every *duplicate* name's own copy, not each unique blob's bytes once.
    hash_counts = Counter(blob.sha256 for blob in library_blobs.values())
    reader_charged_bytes = sum(
        unique_blobs[h].length * n for h, n in hash_counts.items()
    )
    # manifest_blob is charged once more, whenever present.
    if manifest_blob is not None:
        reader_charged_bytes += unique_blobs[manifest_blob].length
    if public_surface_blob is not None:
        reader_charged_bytes += unique_blobs[public_surface_blob].length
    if reader_charged_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
        raise SnapshotError(
            f"{p}: writing this bundle's content, once every duplicate "
            f"library name's own copy is counted ({reader_charged_bytes} "
            f"bytes), would exceed the {DEFAULT_MAX_BUNDLE_DECODED_BYTES} "
            "byte aggregate safety limit read_bundle_facts_archive() "
            "enforces on load -- refusing to write an archive that could "
            "not be reopened."
        )

    container_manifest = {
        "artifact_type": BUNDLE_ARCHIVE_ARTIFACT_TYPE,
        "schema_version": BUNDLE_ARCHIVE_SCHEMA_VERSION,
        # Not facts.schema_version -- the same writer rule as
        # bundle_facts_to_dict()'s own schema_version field (Codex).
        # 5 when any member blob is a sectioned document (ADR-062 D14/D15).
        "bundle_facts_schema_version": document_schema_version(
            facts,
            sectioned_members=any(blob.sectioned for blob in unique_blobs.values()),
        ),
        "variant_fingerprint": facts.variant_fingerprint,
        # Sorted by name so two logically-equal BundleFacts don't produce
        # different archive bytes.
        "library_blobs": {
            name: library_blobs[name].sha256 for name in sorted(library_blobs)
        },
        "manifest_blob": manifest_blob,
        # Also sorted -- unordered-by-name key/value data.
        "filesystem_aliases": {
            name: list(aliases)
            for name, aliases in sorted(facts.filesystem_aliases.items())
        },
        "library_filenames": dict(sorted(facts.library_filenames.items())),
        "degraded_members": dict(sorted(facts.degraded_members.items())),
        "inventory_complete": facts.inventory_complete,
        # The release's one public contract, by content hash. Recorded
        # here as well as in the JSON document because the container
        # declares `bundle_facts_schema_version: 4` above the moment the
        # block exists -- omitting it would make an archive claim to
        # carry a contract it silently dropped, and its members would
        # then be reconciled against nothing on reload. Omitted, not
        # `null`, when there is none, so every pre-v4 archive is
        # byte-identical.
        **(
            {"public_surface_blob": public_surface_blob}
            if public_surface_blob is not None
            else {}
        ),
    }
    # A third cap: manifest.json's own reader-side size ceiling. Checked
    # incrementally via iterencode() (fully materializing the string
    # first would defeat the point, Codex); a single oversized value
    # needs its own pre-check since iterencode() yields it as one chunk.
    oversized = oversized_raw_string(container_manifest, DEFAULT_MAX_MANIFEST_BYTES)
    if oversized is not None:
        _, oversized_bytes = oversized
        raise SnapshotError(
            f"{p}: this bundle's manifest.json contains a single string "
            f"value of at least {oversized_bytes} bytes, alone exceeding "
            f"the {DEFAULT_MAX_MANIFEST_BYTES} byte safety limit "
            "read_bundle_facts_archive() enforces on load -- refusing to "
            "write an archive that could not be reopened."
        )
    manifest_member_bytes = 0
    for chunk in _json.JSONEncoder(indent=2).iterencode(container_manifest):
        manifest_member_bytes += len(chunk.encode("utf-8"))
        if manifest_member_bytes > DEFAULT_MAX_MANIFEST_BYTES:
            raise SnapshotError(
                f"{p}: this bundle's manifest.json would be more than "
                f"{manifest_member_bytes} bytes, exceeding the "
                f"{DEFAULT_MAX_MANIFEST_BYTES} byte safety limit "
                "read_bundle_facts_archive() enforces on load -- refusing "
                "to write an archive that could not be reopened."
            )

    # Sorted by content hash: member order (and so the archive's own bytes
    # and `stored_sha256`) stays a deterministic function of content alone,
    # independent of the order the blobs were spooled in. Reading each
    # payload back from the spool one at a time is what keeps that
    # determinism without holding every payload resident to sort them.
    with BundleArchiveWriter(p) as writer:
        for h in sorted(unique_blobs):
            writer.put_blob(spool.read_bytes(unique_blobs[h]))
        writer.write_manifest(container_manifest)
    # `writer.stored_sha256`/`writer.stored_size_bytes` come from
    # BundleArchiveWriter.close()'s own still-private temp file, before
    # os.replace() publishes it -- not re-derived via a fresh open()/
    # stat() after the `with` block, which a concurrent writer's
    # different generation could otherwise make describe (Codex review).
    assert writer.stored_sha256 is not None
    assert writer.stored_size_bytes is not None
    return SnapshotWriteResult(
        path=p,
        # NONE, not ZSTD: `compression` describes the *outer envelope* --
        # a ZIP (`PK\x03\x04`). The zstd is real but internal (per-member),
        # so claiming ZSTD here would mislead an independent sniff.
        compression=SnapshotCompression.NONE,
        decoded_size_bytes=decoded_size_bytes,
        stored_size_bytes=writer.stored_size_bytes,
        stored_sha256=writer.stored_sha256,
    )


def read_bundle_facts_archive(
    path: str | Path,
    *,
    snapshot_from_dict: Callable[[dict[str, Any]], AbiSnapshot],
    _fp: Any | None = None,
    max_json_object_nodes: int = DEFAULT_MAX_JSON_OBJECT_NODES,
) -> BundleFacts:
    """Read a G40 content-addressed zip archive at *path* back into a
    :class:`~abicheck.model.bundle_facts.BundleFacts`.

    Loads every library's blob -- a caller wanting only one library's
    snapshot uses ``storage.bundle_archive.BundleArchiveReader`` directly.

    *_fp*, when given, is an already-open fd reused from
    ``maybe_read_bundle_facts_archive``'s own format sniff (Codex).

    *max_json_object_nodes* overrides :data:`DEFAULT_MAX_JSON_OBJECT_NODES`
    for this call's per-blob budget -- see that constant's own docstring."""
    import os

    from ..bundle_manifest import manifest_from_dict
    from ..errors import IncompatibleSnapshotSchemaError, SnapshotError
    from .bundle_archive import BundleArchiveReader
    from .client_baseline_archive import (
        CLIENT_BASELINE_ARCHIVE_TYPE,
        CLIENT_BASELINE_PROFILE_ENV,
        ClientBaselineProfile,
    )
    from .client_baseline_graph import restore_graph_reference

    def _load_blob_json(raw: bytes, description: str) -> Any:
        return load_bundle_facts_blob_json(
            raw,
            max_json_object_nodes=max_json_object_nodes,
            path=path,
            description=description,
        )

    def _load_snapshot_dict(blob: dict[str, Any], description: str) -> AbiSnapshot:
        # snapshot_from_dict() can leak a raw TypeError/KeyError/
        # AttributeError for a malformed nested shape (e.g. {"functions":
        # [None]}) instead of this module's own SnapshotError (Codex).
        try:
            with owned_input():
                return snapshot_from_dict(blob)
        except (TypeError, KeyError, AttributeError, IndexError) as exc:
            raise SnapshotError(
                f"{path}: {description} has a malformed snapshot shape: {exc}"
            ) from exc

    reader_cm = (
        BundleArchiveReader.from_open_file(_fp, path)
        if _fp is not None
        else BundleArchiveReader.open(path)
    )
    with reader_cm as reader:
        manifest = reader.read_manifest()
        profile = None
        if manifest.get("artifact_type") == CLIENT_BASELINE_ARCHIVE_TYPE:
            member = os.environ.get(CLIENT_BASELINE_PROFILE_ENV)
            if member is None:
                raise SnapshotError(
                    f"{path}: a client baseline profile must be selected"
                )
            profile = ClientBaselineProfile(reader, path, manifest, member)
            manifest = profile.manifest
        blob_reader = profile if profile is not None else reader
        detached_graphs = profile is not None and profile.detached_graphs
        validate_bundle_archive_artifact_type(manifest, path=path)
        # The *container's* own schema_version (manifest/blob shape) is a
        # separate axis from bundle_facts_schema_version (the BundleFacts
        # shape it encodes) -- see the two constants' own comments. Both
        # keys are required, not defaulted: no pre-v1 layout ever existed,
        # so an absent key must not silently masquerade as v1 either (Codex).
        for _field, _max in (
            ("schema_version", BUNDLE_ARCHIVE_SCHEMA_VERSION),
            ("bundle_facts_schema_version", BUNDLE_FACTS_SCHEMA_VERSION),
        ):
            if _field not in manifest:
                raise IncompatibleSnapshotSchemaError(
                    f"{path}: manifest is missing required key {_field!r}."
                )
            _v = require_int_schema_version(manifest[_field], field=_field, path=path)
            if not 1 <= _v <= _max:
                raise IncompatibleSnapshotSchemaError(
                    f"{path}: manifest {_field} {_v} is not a version this "
                    f"abicheck supports (1..{_max})."
                )
            if _field == "bundle_facts_schema_version":
                bundle_facts_schema_version = _v
        if "library_blobs" not in manifest:
            raise ValueError(
                "bundle archive: manifest.json is missing required key "
                "'library_blobs' -- not a BundleArchiveWriter-produced archive"
            )
        library_blobs = manifest["library_blobs"]
        if not isinstance(library_blobs, dict):
            raise ValueError(
                "bundle archive: 'library_blobs' must be a mapping, got "
                f"{type(library_blobs).__name__}"
            )
        # Each value must be a content-hash string -- an unvalidated list/
        # dict reaches snapshot_cache/blob_cache below and raises a raw
        # TypeError instead of this module's own error type.
        for _name, _h in library_blobs.items():
            if not isinstance(_h, str):
                raise ValueError(
                    f"bundle archive: 'library_blobs[{_name!r}]' must be a "
                    f"content-hash string, got {type(_h).__name__}"
                )
        # Bound the *name count* independently of decoded-byte size: each
        # name referencing a shared blob still materializes its own
        # AbiSnapshot graph -- checked before any read.
        if len(library_blobs) > DEFAULT_MAX_LIBRARY_COUNT:
            raise SnapshotError(
                f"{path}: this bundle archive's manifest names "
                f"{len(library_blobs)} libraries, exceeding the "
                f"{DEFAULT_MAX_LIBRARY_COUNT} safety limit -- refusing to "
                "continue loading (possible object-count amplification "
                "attack, or a genuinely oversized bundle)."
            )
        # Aggregate cap plus a cache keyed by hash so shared blobs decompress once.
        total_decoded = 0
        blob_cache: dict[str, bytes] = {}
        shared_blob_roles = (
            manifest.get("manifest_blob"),
            manifest.get("public_surface_blob"),
        )

        def _cached_blob(h: str) -> bytes:
            nonlocal total_decoded
            cached = blob_cache.get(h)
            if cached is not None:
                return cached
            # Pass the *remaining* aggregate allowance as this read's own
            # per-blob cap, not read_blob's full 1 GiB default -- else peak
            # decoded memory could exceed the whole-load limit.
            remaining = DEFAULT_MAX_BUNDLE_DECODED_BYTES - total_decoded
            if remaining <= 0:
                raise SnapshotError(
                    f"{path}: this bundle archive's total decoded size "
                    f"exceeds the {DEFAULT_MAX_BUNDLE_DECODED_BYTES} byte "
                    "safety limit across its library_blobs -- refusing to "
                    "continue loading (possible decompression bomb, or a "
                    "genuinely oversized bundle)."
                )
            raw = blob_reader.read_blob(h, max_decoded_bytes=remaining)
            total_decoded += len(raw)
            if h in shared_blob_roles:
                blob_cache[h] = raw
            return raw

        # read_blob() verifies the blob's *hash*, not its JSON *shape* -- a
        # blob that legitimately decodes to a list/scalar must raise this
        # module's own error type below, not a raw AttributeError.
        #
        # snapshot_cache is keyed by hash too, alongside blob_cache above,
        # avoiding a repeat snapshot_from_dict() call per name sharing one
        # blob. Each *name* still gets its own AbiSnapshot instance
        # (mutable, so no two names may alias one object): the first-built
        # instance is held unmodified, every later name sharing that hash
        # gets a deep copy.
        snapshot_cache: dict[str, AbiSnapshot] = {}
        snapshot_blob_len: dict[str, int] = {}
        per_library_snapshots: dict[str, AbiSnapshot] = {}
        for name, h in library_blobs.items():
            cached_snapshot = snapshot_cache.get(h)
            if cached_snapshot is not None:
                # blob_cache/total_decoded above only charge a shared
                # blob's bytes *once* -- but every duplicate name here
                # still materializes its own deep-copied AbiSnapshot
                # object graph, so many names sharing one blob could
                # amplify past the aggregate cap in live objects alone.
                # Charge each copy's own blob byte length against budget.
                copy_bytes = snapshot_blob_len[h]
                if total_decoded + copy_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
                    raise SnapshotError(
                        f"{path}: this bundle archive's total decoded "
                        f"size exceeds the {DEFAULT_MAX_BUNDLE_DECODED_BYTES} "
                        "byte safety limit once every duplicate library "
                        "name's own materialized copy is counted -- "
                        "refusing to continue loading (possible "
                        "object-count amplification attack, or a "
                        "genuinely oversized bundle)."
                    )
                total_decoded += copy_bytes
                # A deep enough value can still blow deepcopy's own
                # recursion budget even after snapshot_from_dict() succeeds.
                try:
                    # perf-ok: each library gets its own copy of a cached snapshot, once
                    per_library_snapshots[name] = copy.deepcopy(cached_snapshot)
                except RecursionError as exc:
                    raise SnapshotError(
                        f"{path}: blob for library {name!r} is too deeply nested to duplicate"
                    ) from exc
                continue
            raw = _cached_blob(h)
            marker_scope = (
                nullcontext()
                if json_text_may_hold_marker(raw)
                else markers_absent_from_source()
            )
            # Keep malformed declaration sections inside the archive's error
            # boundary even when the original JSON proves renumbering is a no-op.
            with gc_paused(), eager_section_decode():
                blob = _load_blob_json(raw, f"blob for library {name!r}")
                snapshot_blob_len[h] = len(raw)
                del raw
                if not isinstance(blob, dict):
                    raise ValueError(
                        f"bundle archive: blob for library {name!r} must decode "
                        f"to a JSON object, got {type(blob).__name__}"
                    )
                require_sectioned_member_version(
                    {name: blob}, bundle_facts_schema_version, what=f"{path}"
                )
                if detached_graphs:
                    graph_bytes = restore_graph_reference(
                        blob,
                        path,
                        remaining_bytes=DEFAULT_MAX_BUNDLE_DECODED_BYTES
                        - total_decoded,
                        max_json_object_nodes=max_json_object_nodes,
                    )
                    total_decoded += graph_bytes
                    snapshot_blob_len[h] += graph_bytes
                    if graph_bytes:
                        # The byte proof only covered the inline part.
                        marker_scope = nullcontext()
                with marker_scope:
                    snap = _load_snapshot_dict(blob, f"blob for library {name!r}")
            snapshot_cache[h] = snap
            per_library_snapshots[name] = snap
        manifest_blob = manifest.get("manifest_blob")
        instantiation_manifest = None
        if manifest_blob is not None:
            # Same validation as library_blobs' values above -- an
            # unvalidated non-string reaches blob_cache.get(h), a keyed
            # dict, raising a raw TypeError (Codex review).
            if not isinstance(manifest_blob, str):
                raise ValueError(
                    "bundle archive: 'manifest_blob' must be a content-hash "
                    f"string, got {type(manifest_blob).__name__}"
                )
            # _cached_blob() charges a hash's raw bytes once; the decode
            # below always builds a fresh object graph regardless of cache
            # hit, so a shared hash's own duplicate materialization must
            # be re-charged here too, same as the per-name loop above.
            was_cached = manifest_blob in blob_cache
            raw_manifest = _cached_blob(manifest_blob)
            if was_cached:
                copy_bytes = len(raw_manifest)
                if total_decoded + copy_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
                    raise SnapshotError(
                        f"{path}: this bundle archive's total decoded size "
                        f"exceeds the {DEFAULT_MAX_BUNDLE_DECODED_BYTES} "
                        "byte safety limit once the instantiation "
                        "manifest's own second materialization is counted "
                        "-- refusing to continue loading (possible "
                        "object-count amplification attack, or a "
                        "genuinely oversized bundle)."
                    )
                total_decoded += copy_bytes
            instantiation_manifest = manifest_from_dict(
                _load_blob_json(raw_manifest, "manifest_blob")
            )
        degraded_members = validated_degraded_members(
            manifest.get("degraded_members", {})
        )
        require_degraded_marker_version(
            degraded_members,
            bundle_facts_schema_version,
            what=f"{path}: bundle archive",
        )
        public_surface_blob = manifest.get("public_surface_blob")
        raw_public_surface = None
        if public_surface_blob is not None:
            if not isinstance(public_surface_blob, str):
                raise ValueError(
                    "bundle archive: 'public_surface_blob' must be a "
                    "content-hash string, got "
                    f"{type(public_surface_blob).__name__}"
                )
            # Charged the same way `manifest_blob` is, including the second
            # materialization of a hash another reference already decoded.
            was_cached = public_surface_blob in blob_cache
            raw_surface_bytes = _cached_blob(public_surface_blob)
            if was_cached:
                copy_bytes = len(raw_surface_bytes)
                if total_decoded + copy_bytes > DEFAULT_MAX_BUNDLE_DECODED_BYTES:
                    raise SnapshotError(
                        f"{path}: this bundle archive's total decoded size "
                        f"exceeds the {DEFAULT_MAX_BUNDLE_DECODED_BYTES} "
                        "byte safety limit once the public surface's own "
                        "second materialization is counted -- refusing to "
                        "continue loading (possible object-count "
                        "amplification attack, or a genuinely oversized "
                        "bundle)."
                    )
                total_decoded += copy_bytes
            raw_public_surface = _load_blob_json(
                raw_surface_bytes, "public_surface_blob"
            )
        if raw_public_surface is not None and not isinstance(raw_public_surface, dict):
            raise ValueError(
                f"{path}: bundle archive 'public_surface' must be a mapping, got "
                f"{type(raw_public_surface).__name__}"
            )
        require_public_surface_marker_version(
            raw_public_surface,
            bundle_facts_schema_version,
            what=f"{path}: bundle archive",
        )
        return BundleFacts(
            schema_version=bundle_facts_schema_version,
            variant_fingerprint=validated_variant_fingerprint(
                manifest.get("variant_fingerprint", DEFAULT_VARIANT_FINGERPRINT)
            ),
            per_library_snapshots=per_library_snapshots,
            manifest=instantiation_manifest,
            filesystem_aliases=validated_alias_map(
                manifest.get("filesystem_aliases", {})
            ),
            library_filenames=validated_filename_map(
                manifest.get("library_filenames", {})
            ),
            degraded_members=degraded_members,
            inventory_complete=validated_inventory_complete(
                manifest.get("inventory_complete", False)
            ),
            public_surface=(
                ReleasePublicSurface.from_dict(raw_public_surface)
                if raw_public_surface is not None
                else None
            ),
        )
