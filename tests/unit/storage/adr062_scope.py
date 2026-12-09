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

"""Which modules in `abicheck/storage/` the ADR-062 sweeps police.

`abicheck/storage/` holds two independent bodies of work: G40's
bundle-archive container and ADR-062's Phase 0 primitives. The sweeps in
this directory state ADR-062's invariants — a lookup key is validated, a
`from_dict` guards its container, a required field is present — and those
are claims about the Phase 0 primitives, not about G40's byte-level
container, which has its own contract in the package's `AGENTS.md`.

The set is defined by **exclusion** rather than by listing the ADR-062
modules, and that direction is the point: a module added to this package is
swept by default, and escapes only when someone states which body of work it
belongs to. Listing the included set instead would mean a new Phase 0 module
silently escapes every sweep here — which is the exact failure this
directory's tests exist to prevent, several times over.

A new G40 module therefore fails these sweeps until it is named below. That
is a loud, one-line resolution, and it errs in the direction that costs a
false alarm rather than a missed defect.
"""

from __future__ import annotations

import pathlib

#: Modules that are not ADR-062 Phase 0 primitives. G40's content-addressed
#: bundle archive and its guards, per `abicheck/storage/AGENTS.md`, plus
#: ADR-063's own snapshot encode/decode/legacy-backfill helpers (Phase 0's
#: Fact[T] pair `fact_codec`/`enum_codec`, Phase 5's `fact_backfill` and the
#: `fact_schema_versions` leaf they share, Phase 2's `entity_id_codec`,
#: which keeps the parse-time `EntityId` carrier out of the wire format, and
#: Phase 3's `surface_graph_codec` and Phase 6's `semantic_ir_codec`, the
#: identical shape for `AbiSnapshot.surface_graph`/`semantic_ir`, plus
#: Track 4/8B's own `types_section_codec`/`graph_section_codec`/
#: `sparse_section_codec` typed per-legacy-section DTOs) — a third,
#: independent body of work in this
#: package, unrelated to either ADR-062's Phase 0 primitives or G40's
#: container. `snapshot_load_normalization` is a fourth, equally unrelated
#: body of work: `serialization.snapshot_from_dict`'s on-load legacy-format
#: migrations (ADR-061 D1's storage-owns-migrations rule), not a Phase 0
#: identity/availability/versioning primitive. `native_identity_aliases` is
#: a fifth: the same class as `bundle_facts_validation` above -- a
#: `BundleFacts`-adjacent storage helper (the `ArtifactRef.native_identity`
#: filename/alias key contract `bundle_facts_store.py`'s writer stamps, plus
#: `abicheck.bundle`'s own reader), not one of the original Phase 0
#: identity/availability/versioning/package primitives this scope tracks.
#: `bounded_read`/`snapshot_prefix` are a sixth: `snapshot_io.py`'s own
#: storage-*envelope* helpers, the same class as `zstd_frame_guard` above
#: (which that module likewise imports directly). One owns "read until n
#: bytes or true EOF" for any reader, the other the bounded decoded-prefix
#: classification built on it -- neither touches the v2 document surface
#: this scope tracks, so neither belongs in the plan's module table.
#: `bundle_facts_codec`/`bundle_facts_archive`/`bundle_facts_package` are a
#: seventh: `BundleFacts`'s own JSON codec, G40 archive format, and
#: multi-artifact `ProjectSnapshot` package adapter (ADR-061 gap E, moved
#: here from the flat `bundle_facts_serialization.py`/`bundle_facts.py`/
#: `bundle_facts_store.py`) -- the same class as `bundle_facts_validation`/
#: `native_identity_aliases` just below: `BundleFacts`-adjacent storage
#: helpers, not one of the Phase 0 identity/availability/versioning/package
#: primitives this scope tracks.
#: `closure_identity` is an eighth, the same class as `snapshot_load_
#: normalization` above: ADR-061 gap B's real owner behind the flat
#: `qualified_name_segments` facade's anonymous/lambda-closure ordinal-
#: identity renumbering -- snapshot string normalization, not a Phase 0
#: identity/availability/versioning/package primitive. `closure_marker_walk`
#: (its marker-pruned walk) and `closure_marking` (the load path's marker
#: proof and reusable marking pass) were split off it and are the same class.
#: `snapshot_codec`/`snapshot_schema_versions`/`snapshot_encode`/
#: `snapshot_decode_declarations`/`snapshot_section_decode`/
#: `snapshot_reliability_flags` are a ninth:
#: ADR-061 gap E closure package 6's real owner behind the flat
#: `serialization.py` facade -- `AbiSnapshot` <-> dict/JSON encode/decode,
#: the schema-version history/thresholds, and the reliability-flag
#: computations, split across several files purely to keep each one under
#: the ADR-061 new-file production line ceiling. Same class as
#: `snapshot_load_normalization` above: real snapshot codec/migration
#: logic, not a Phase 0 identity/availability/versioning/package primitive.
#: `json_stream`/`json_chunked_write`/`snapshot_stream_write` are an
#: eleventh, and the same class as `zstd_frame_guard` above: *how* a
#: document is written, not *what* one contains. Two are JSON encoders
#: (indent-aware with lazy members, and the compact chunked writer moved
#: here from `dumper_cache.py`) and the third feeds a fragment stream
#: through `snapshot_io`'s existing envelope. None stores a document, owns a
#: schema, or has a v2 surface, so none belongs in the plan's Phase 0 module
#: table.
#: `snapshot_digest_cache` is a tenth, and rides with that ninth group: the
#: run-scoped memo for `snapshot_encode.snapshot_content_digest`, whose
#: whole subject is how often that codec's serialization runs within one
#: comparison. It stores no document, owns no schema and has no v2 surface
#: -- a performance property of the codec, not a Phase 0 primitive.
NON_ADR062_MODULES = frozenset(
    {
        "bounded_read",
        "snapshot_prefix",
        "bundle_archive",
        "bundle_archive_cd_guard",
        "bundle_archive_json_guard",
        "bundle_facts_validation",
        "bundle_facts_codec",
        "bundle_facts_archive",
        "bundle_facts_package",
        # The shared client transport composes G40 archives.
        "client_baseline_archive",
        "client_baseline_graph",
        # The `--bundle-facts-out` member spool: the G40 archive's own
        # blobs, held on disk until the BundleFacts writer runs -- part of
        # that codec group, not a Phase 0 primitive.
        "bundle_facts_spool",
        "native_identity_aliases",
        "json_budget",
        "zstd_frame_guard",
        "fact_codec",
        "fact_backfill",
        "fact_schema_versions",
        "enum_codec",
        "entity_id_codec",
        # ADR-075: the extraction_scope / per-entity ownership side table.
        "extraction_scope_codec",
        "surface_graph_codec",
        "graph_table_codec",
        "semantic_ir_codec",
        "types_section_codec",
        "graph_section_codec",
        "sparse_section_codec",
        "snapshot_load_normalization",
        "closure_identity",
        "closure_marker_walk",
        "closure_marking",
        "snapshot_codec",
        "snapshot_schema_versions",
        "snapshot_encode",
        "snapshot_decode_declarations",
        "snapshot_section_decode",
        "snapshot_reliability_flags",
        "snapshot_digest_cache",
        # ADR-062 D16's evidence role for an `AbiSnapshot` (memo, persisted
        # digest side table, order of work): rides with `snapshot_digest_cache`.
        "snapshot_evidence",
        "json_stream",
        # JSON decoder scheduling/ownership helper, not a v2 document primitive.
        "json_strings",
        # A GC-paused `json.loads` for AST/projection documents: a parse
        # helper beside json_stream, not an ADR-062 Phase 0 primitive.
        "acyclic_json",
        "json_chunked_write",
        "snapshot_stream_write",
        # The incremental gzip/zstd encoder `snapshot_stream_write` feeds:
        # the same snapshot-envelope body of work, not an ADR-062 Phase 0
        # primitive.
        "incremental_encode",
        # zstd's compressor call and worker policy, split out of
        # `snapshot_io`'s write path: the same envelope body of work.
        "zstd_compress",
        # `SectionDTO` payloads without the DTO's freeze/thaw round trip,
        # for the sectioned-snapshot loader/writer: a performance property
        # of that codec, like `snapshot_digest_cache`, not a primitive.
        "section_payload",
        # The derived-AST handoff: it lets a final AST consumer take a
        # cheap derived form (the header-graph projection) instead of a
        # parsed tree. It lives here because ADR-061 routes cache
        # management to `storage`, not because it is a storage *format*
        # primitive -- it defines no on-disk shape, has no `from_dict`, no
        # lookup key and no versioned document, so every invariant this
        # directory sweeps for is vacuous against it.
        "derived_ast",
        # The header-AST on-disk/in-process cache (moved from the root
        # `dumper_cache.py`): cache management ADR-061 routes to `storage`.
        # Its keys are content digests it computes itself, not caller
        # lookups into a stored document, and it owns no versioned v2
        # document, so it is not a Phase 0 primitive either.
        "header_ast_cache",
    }
)

STORAGE_PACKAGE = pathlib.Path("abicheck/storage")


def adr062_module_paths() -> list[pathlib.Path]:
    """Every ADR-062 Phase 0 module, `__init__` excluded."""
    return sorted(
        path
        for path in STORAGE_PACKAGE.glob("*.py")
        if path.stem != "__init__" and path.stem not in NON_ADR062_MODULES
    )
