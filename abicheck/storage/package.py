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

"""The `ProjectSnapshot` package's manifest, refs, and object-store
abstraction — ADR-062 D6/D7 (storage-format-v2 plan A1.1).

D6 converges baseline sets, `BundleFacts`, and per-library snapshots onto
one content-addressed layout::

    project.abicheck/
      manifest.json            # small; loads immediately
      refs/variants/<variant-id>.json
      refs/artifacts/<artifact-id>.json
      objects/sha256/<aa>/<digest>.json.zst
      indexes/index.sqlite     # optional, rebuildable, never canonical truth

This module is the *logical* half of that layout: the manifest and ref
records a reader assembles before deciding what section content to load,
the path-layout functions every writer agrees on, and :class:`ObjectStore`
— the digest-addressed `put`/`get`/`has` abstraction D7's "stored once,
referenced by digest" evidence is built on.

It is deliberately **not** the physical half. ADR-059's envelope
(compression detection, atomic writes, decompression-bomb limits) stays in
`abicheck/snapshot_io.py` and is not reimplemented here — and per this
package's own `AGENTS.md`, a migrated layer may import only `model`, so this
module could not wrap `snapshot_io` even if that were the right layering.
:class:`ObjectStore` is therefore a protocol, not a filesystem client: a
real, `.tar.zst`-transportable store is a concrete implementation built over
both this module and `snapshot_io`, the same way `InMemoryObjectStore` is
built over nothing but this module's own digest functions. Nothing here
reads or writes a byte of an actual file.

`PackageManifest`, `VariantRef`, and `ArtifactRef` are the in-memory
document model of `manifest.json`'s content plus the per-variant and
per-artifact ref documents it names — one Python object graph, fanned out to
disk by `abicheck/project_snapshot_store.py`'s `write_project_manifest`
(`variant_ref_relpath`/`artifact_ref_relpath`/`object_relpath` fix the path
convention that writer follows, so a future implementation can't invent a
second layout). `PackageManifest.project_sections` (ADR-062 A1.4/A1.5) is a
general mechanism for cross-library evidence stored once and referenced by
every `ArtifactRef` that shares it; the multi-artifact `BundleFacts` package
(`abicheck/bundle_facts_store.py`, wrapping `storage/import_bundle_facts.py`)
does not use it today — its own bundle-composition facts fold onto one
`VariantRef.sections` entry instead, per that module's own docstring.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from .canonical import (
    copy_of_canonical_form,
    raw_digest,
    semantic_digest_of_canonical_form,
    strip_capture_metadata,
)
from .guards import (
    binary_buffer as _is_binary_buffer,
    decision_key as _decision_key,
    identity_text as _identity_text,
    instance_of as _instance_of,
    mapping as _mapping,
    provenance_text as _provenance_text,
    required_field as _required_field,
    row_sequence as _row_sequence,
)
from .ref_ids import (
    REF_SUFFIX as _REF_SUFFIX,
    reject_filesystem_collisions as _reject_filesystem_collisions,
    safe_ref_id as _safe_ref_id,
)
from .storage_versions import StorageVersions

__all__ = [
    "MANIFEST_RELPATH",
    "SECTION_KINDS",
    "ObjectRef",
    "VariantRef",
    "ArtifactRef",
    "artifact_object_refs",
    "PackageManifest",
    "ObjectStore",
    "InMemoryObjectStore",
    "object_relpath",
    "variant_ref_relpath",
    "artifact_ref_relpath",
]

#: The manifest's fixed, package-relative path — D6.
MANIFEST_RELPATH = "manifest.json"

_VARIANT_REF_DIR = "refs/variants"
_ARTIFACT_REF_DIR = "refs/artifacts"
_OBJECT_DIR = "objects"

#: D8's section kinds. Membership in `ArtifactRef.sections` is deliberately
#: not restricted to this set at the data-model level — a new section kind
#: is a producer decision, not something this leaf should gate — but it is
#: the vocabulary D8 names, kept here for a caller that wants it explicitly.
SECTION_KINDS = (
    "binary",
    "declarations",
    "types",
    "layout",
    "debug",
    "build",
    "source_abi",
    "graph",
    "provenance",
    "diagnostics",
    "raw_refs",
)


def variant_ref_relpath(variant_id: str) -> str:
    """The package-relative path of one variant's ref document — D6."""
    return f"{_VARIANT_REF_DIR}/{_safe_ref_id(variant_id, 'variant_id')}{_REF_SUFFIX}"


def artifact_ref_relpath(artifact_id: str) -> str:
    """The package-relative path of one artifact's ref document — D6."""
    return (
        f"{_ARTIFACT_REF_DIR}/{_safe_ref_id(artifact_id, 'artifact_id')}{_REF_SUFFIX}"
    )


def object_relpath(digest: str) -> str:
    """The deterministic package-relative path a content digest addresses.

    `digest` is the `"<algorithm>:<hex>"` form
    `abicheck.storage.canonical.semantic_digest` returns. D6 fans objects out
    under a two-character prefix of the hex digest
    (`objects/sha256/<aa>/<digest>.json`), matching Git's own object layout,
    so a project with hundreds of thousands of stored sections doesn't put
    them all in one directory.

    This decides only the *logical* path a manifest reference and a physical
    writer must agree on — never the bytes stored there; a real writer adds
    its own physical suffix (`.json`, `.json.zst`, ...) per ADR-059's envelope.

    Validated against `hashlib`'s own algorithm/digest-size semantics, not a
    hand-rolled character class: an earlier `str.isalnum()` check rejected
    `semantic_digest`'s own canonical spelling for some algorithms (`"sha3_
    256"` contains `_`) while still accepting an impossible address like
    `"sha256:ab"` or an unknown algorithm outright. The two checks must
    agree on what `semantic_digest` can actually produce.
    """
    if not isinstance(digest, str):
        raise TypeError(
            f"digest must be a string, not {type(digest).__name__} ({digest!r})"
        )
    algorithm, separator, hexdigest = digest.partition(":")
    if not separator or not algorithm or not hexdigest:
        raise ValueError(f"digest must be in '<algorithm>:<hex>' form, got {digest!r}")
    try:
        probe = hashlib.new(algorithm)
    except (ValueError, TypeError):
        raise ValueError(
            f"{algorithm!r} is not a hashlib-known digest algorithm: {digest!r}"
        ) from None
    if probe.name != algorithm:
        # `hashlib.new` accepts aliases (`SHA256`, `sha-256`) and resolves
        # them to one canonical spelling -- but `semantic_digest` always
        # writes that spelling (`digester.name`), never the caller's own, so
        # a reference built from an alias would compute a path the object
        # store never actually put anything under.
        raise ValueError(
            f"{algorithm!r} is not the canonical spelling of a digest "
            f"algorithm ({probe.name!r} is); a reference must use the exact "
            f"spelling semantic_digest() writes, not an alias: {digest!r}"
        )
    if algorithm not in hashlib.algorithms_guaranteed:
        # Available-but-not-guaranteed (`sm3`/`ripemd160` on a typical Linux
        # OpenSSL build) fails to load on a platform without it (Codex
        # review).
        raise ValueError(
            f"{algorithm!r} is not in hashlib.algorithms_guaranteed, so it "
            f"is not portable to every platform this package might be read "
            f"on: {digest!r}"
        )
    digest_size = probe.digest_size
    if digest_size == 0:
        # An extendable-output function (SHAKE and friends) has no fixed
        # digest size -- `semantic_digest` itself refuses it too.
        raise ValueError(
            f"{algorithm!r} has no fixed digest size, so it cannot address a "
            f"stored object: {digest!r}"
        )
    if len(hexdigest) != digest_size * 2 or not all(
        char in "0123456789abcdef" for char in hexdigest
    ):
        raise ValueError(
            f"{algorithm!r} produces a {digest_size * 2}-character lowercase "
            f"hex digest, not {digest!r}"
        )
    return f"{_OBJECT_DIR}/{algorithm}/{hexdigest[:2]}/{hexdigest}.json"


def _validated_sections(raw: Any, field_name: str) -> Mapping[str, ObjectRef]:
    """A `str -> ObjectRef` sections mapping, guarded and key-sorted --
    shared by `VariantRef.sections`, `ArtifactRef.sections`, and
    `PackageManifest.project_sections` (D6/D8/A1.5), the same content shape
    at three different scopes."""
    _mapping(raw, field_name)
    sections: dict[str, ObjectRef] = {}
    for key, value in raw.items():
        sections[_decision_key(key, f"{field_name} key")] = _instance_of(
            value, ObjectRef, f"{field_name}[{key!r}]"
        )
    return MappingProxyType(dict(sorted(sections.items())))


def _normalized_text_mapping(raw: Any, field_name: str) -> Mapping[str, str]:
    """A `str -> str` coordinate mapping, guarded and canonically sorted.

    Used for `VariantRef.declared`/`.captured` and `ArtifactRef.native_identity`
    alike: each is a small set of named facts (`target`, `compiler_family`,
    `build_id`, ...) that a decision compares to match or distinguish records,
    so both the keys and the values go through the same guards
    `AvailabilityLedger`'s family names and `ProducerIdentity`'s fields use —
    a key is a `decision_key` (coercing it would let two distinct axes
    collapse into one, with iteration order picking the survivor) and a
    value is `provenance_text` (coercing it would make two genuinely
    different facts compare equal).

    Returned as a read-only, key-sorted `MappingProxyType` so the state
    itself is canonical rather than only its serialized form — the same
    "a canonical view over non-canonical state still leaks through `__eq__`"
    rule `StorageVersions.section_schema_versions` already applies.
    """
    _mapping(raw, field_name)
    normalized: dict[str, str] = {}
    for key, value in raw.items():
        normalized[_decision_key(key, f"{field_name} key")] = _provenance_text(
            value, f"{field_name}[{key!r}]"
        )
    return MappingProxyType(dict(sorted(normalized.items())))


@dataclass(frozen=True)
class ObjectRef:
    """A reference to one content-addressed object — ADR-062 D7.

    `kind` names the section or evidence class this object holds
    (`"declarations"`, `"graph"`, `"build_source_pack"`, ...) so a reader can
    tell what it is being asked to load before fetching it. `digest` is the
    object's content address (`semantic_digest` form) — two `ObjectRef`s with
    equal digests name the same stored object regardless of what `kind` or
    `size` either producer happened to record for it, since the object
    store's own identity is the digest alone.

    `size` is an informational, uncompressed byte count a reader may use to
    decide whether to defer loading a section; it is never part of the
    reference's identity, which is why it is not part of any equality this
    module treats as meaningful — two `ObjectRef`s differing only in `size`
    still point at one object.
    """

    kind: str
    digest: str
    size: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _identity_text(self.kind, "kind"))
        object.__setattr__(self, "digest", _identity_text(self.digest, "digest"))
        if not self.kind:
            raise ValueError("ObjectRef.kind must not be empty")
        if not self.digest:
            raise ValueError("ObjectRef.digest must not be empty")
        # A reference whose digest isn't `object_relpath`'s own grammar can
        # be constructed and serialized here, then fail only once a writer
        # tries to place it -- the same value the manifest already accepted
        # as a valid reference turning out not to address anything. Reusing
        # the parser itself (rather than restating the grammar) means the
        # two can never drift apart on what a well-formed digest looks like;
        # the resulting path is discarded, since only the validation is
        # wanted here.
        object_relpath(self.digest)
        size = self.size
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise TypeError(f"ObjectRef.size must be a non-negative int, not {size!r}")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "digest": self.digest}
        if self.size:
            out["size"] = self.size
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ObjectRef:
        _mapping(data, "an object reference")
        size = data.get("size", 0)
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            # `size` is informational — no decision reads it (see the class
            # docstring) — so a malformed value degrades to "unknown" rather
            # than aborting the load of an otherwise well-formed reference.
            size = 0
        return cls(
            kind=_required_field(data, "kind", "an object reference"),
            digest=_required_field(data, "digest", "an object reference"),
            size=size,
        )


@dataclass(frozen=True)
class VariantRef:
    """One matched build variant — ADR-062 D9.

    Stable variant identity (target, compiler family, feature toggles) is
    kept separate from state that may legitimately change between releases
    *inside* the same variant (compiler version, standard, flags, artifact
    membership): `declared` and `captured` are two independent coordinate
    maps rather than one merged one, so a later comparison can tell a
    genuine variant boundary apart from an ordinary version bump. Neither
    map's shape is fixed here — the coordinate vocabulary is a capture-time
    decision this leaf does not need to know.

    `artifact_ids` is membership: which artifacts (by id) this variant's
    captured evidence covers. It is stored as a stable-sorted tuple, not a
    set, because — unlike `declared`/`captured`, whose *keys* are what a
    decision compares — this field is itself the payload D5 says an
    unordered collection needs an explicit sort key for.

    `sections` mirrors `ArtifactRef.sections` one level up, for content that
    describes the *variant's whole membership* rather than any one artifact
    — a persisted `BundleFacts`/baseline-set's own container-level facts
    (ADR-063 Track C 8B: `storage.import_bundle_facts`/
    `storage.import_baseline_set`), which name no single artifact.
    """

    variant_id: str
    declared: Mapping[str, str] = field(default_factory=dict)
    captured: Mapping[str, str] = field(default_factory=dict)
    artifact_ids: tuple[str, ...] = ()
    sections: Mapping[str, ObjectRef] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # `_safe_ref_id`, not `_identity_text`: this id becomes the literal
        # filename `variant_ref_relpath` builds, so a value that function
        # would refuse must be refused here too -- accepting it here and
        # rejecting it only once a writer tries to place the file would let
        # an otherwise-valid-looking manifest turn out to be unwritable.
        object.__setattr__(
            self, "variant_id", _safe_ref_id(self.variant_id, "variant_id")
        )
        object.__setattr__(
            self, "declared", _normalized_text_mapping(self.declared, "declared")
        )
        object.__setattr__(
            self, "captured", _normalized_text_mapping(self.captured, "captured")
        )
        ids = _row_sequence(self.artifact_ids, "artifact_ids")
        # Each entry is itself a foreign artifact_id, which becomes the
        # literal filename `artifact_ref_relpath` builds for that artifact --
        # the identical reasoning as `variant_id` above, one level over.
        checked_ids = [
            _safe_ref_id(artifact_id, f"artifact_ids[{index}]")
            for index, artifact_id in enumerate(ids)
        ]
        # Sorted and deduplicated: membership is a set of ids, and its
        # serialized order must not depend on the order a caller happened to
        # collect it in (D5's array-with-a-stable-sort-key rule, applied to a
        # plain identifier list rather than a JSON document).
        object.__setattr__(self, "artifact_ids", tuple(sorted(set(checked_ids))))
        object.__setattr__(
            self, "sections", _validated_sections(self.sections, "sections")
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"variant_id": self.variant_id}
        if self.declared:
            out["declared"] = dict(self.declared)
        if self.captured:
            out["captured"] = dict(self.captured)
        if self.artifact_ids:
            out["artifact_ids"] = list(self.artifact_ids)
        if self.sections:
            out["sections"] = {k: v.to_dict() for k, v in self.sections.items()}
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VariantRef:
        _mapping(data, "a variant reference")
        sections_raw = data.get("sections", {})
        _mapping(sections_raw, "sections")
        sections = {
            key: ObjectRef.from_dict(value) for key, value in sections_raw.items()
        }
        return cls(
            variant_id=_required_field(data, "variant_id", "a variant reference"),
            declared=data.get("declared", {}),
            captured=data.get("captured", {}),
            artifact_ids=data.get("artifact_ids", ()),
            sections=sections,
        )


@dataclass(frozen=True)
class ArtifactRef:
    """One artifact — a native binary, or a header-only/Python-visible
    member with no binary at all — ADR-062 D6.

    `kind` names what the artifact *is* (`"elf"`, `"pe"`, `"macho"`,
    `"python"`, `"header_only"`, ...), never how it should be resolved: D6
    requires every artifact kind to be representable, with bundle-level
    *resolution* declared as an ELF-only capability by whatever consumes this
    reference rather than by this leaf silently excluding non-ELF entries.

    `native_identity` carries whatever content/build identity the artifact's
    own kind actually has (`content_sha256`, ELF `build_id`, Mach-O `uuid`,
    PE/PDB `pdb_guid_age`, ...) as a small `str -> str` fact map, the same
    shape `VariantRef.declared`/`.captured` use — the top-level
    `AbiSnapshot.build_id` field this replaces means an opaque CI identifier
    and is deliberately not reused here (see the ADR's D6).

    `sections` maps a D8 section kind to the object holding it. An artifact
    need not carry every section — a header-only target has no `"binary"`
    section at all — and D8 sections are independently addressable precisely
    so that absence here is a real, representable fact rather than a default
    standing in for one.
    """

    artifact_id: str
    variant_id: str
    kind: str
    native_identity: Mapping[str, str] = field(default_factory=dict)
    sections: Mapping[str, ObjectRef] = field(default_factory=dict)
    #: ADR-062 D16's `evidence` digest of the document these sections hold
    #: (`storage.evidence_digest`), or `None` when the writer recorded none.
    #: Optional and ignorable: written only when set, so a ref without it
    #: keeps its exact bytes and `ref_digest`; a reader that predates it
    #: ignores the key (and still verifies it, through `ref_digest`).
    evidence_digest: str | None = None
    #: ADR-062 D14/D15: the object holding the snapshot's wire carriers
    #: (`wire_extensions.WireExtensions.to_wire`) -- failed and blocked
    #: section states, unknown sections, header and record extensions -- or
    #: `None` when it has none. Written only when set, and a ref that sets it
    #: is stored at `ref_schema_version` 2 (`package_publish.ref_document`),
    #: so a reader that predates it refuses the ref instead of reading the
    #: sections it leaves out as empty.
    carriers: ObjectRef | None = None

    def __post_init__(self) -> None:
        if self.evidence_digest is not None:
            object_relpath(self.evidence_digest)  # refuses a malformed digest
        if self.carriers is not None and not isinstance(self.carriers, ObjectRef):
            raise TypeError("ArtifactRef.carriers must be an ObjectRef or None")
        # `_safe_ref_id`, not `_identity_text`: both ids become literal
        # filenames (this artifact's own `artifact_ref_relpath`, and its
        # owning variant's `variant_ref_relpath`), so a value either helper
        # would refuse must be refused here too, at construction, rather
        # than accepted into a manifest that later can't be written.
        object.__setattr__(
            self, "artifact_id", _safe_ref_id(self.artifact_id, "artifact_id")
        )
        object.__setattr__(
            self, "variant_id", _safe_ref_id(self.variant_id, "variant_id")
        )
        object.__setattr__(self, "kind", _identity_text(self.kind, "kind"))
        if not self.kind:
            raise ValueError("ArtifactRef.kind must not be empty")
        object.__setattr__(
            self,
            "native_identity",
            _normalized_text_mapping(self.native_identity, "native_identity"),
        )
        object.__setattr__(
            self, "sections", _validated_sections(self.sections, "sections")
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "artifact_id": self.artifact_id,
            "variant_id": self.variant_id,
            "kind": self.kind,
        }
        if self.native_identity:
            out["native_identity"] = dict(self.native_identity)
        if self.sections:
            out["sections"] = {k: v.to_dict() for k, v in self.sections.items()}
        if self.evidence_digest is not None:
            out["evidence_digest"] = self.evidence_digest
        if self.carriers is not None:
            out["carriers"] = self.carriers.to_dict()
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ArtifactRef:
        _mapping(data, "an artifact reference")
        sections_raw = data.get("sections", {})
        _mapping(sections_raw, "sections")
        sections = {
            key: ObjectRef.from_dict(value) for key, value in sections_raw.items()
        }
        return cls(
            artifact_id=_required_field(data, "artifact_id", "an artifact reference"),
            variant_id=_required_field(data, "variant_id", "an artifact reference"),
            kind=_required_field(data, "kind", "an artifact reference"),
            native_identity=data.get("native_identity", {}),
            sections=sections,
            evidence_digest=data.get("evidence_digest"),
            carriers=(
                None
                if (carriers_raw := data.get("carriers")) is None
                else ObjectRef.from_dict(carriers_raw)
            ),
        )


def artifact_object_refs(artifact: ArtifactRef) -> tuple[ObjectRef, ...]:
    """Every object *artifact* names: its sections, then its carriers."""
    refs = tuple(artifact.sections.values())
    return (*refs, artifact.carriers) if artifact.carriers is not None else refs


@dataclass(frozen=True)
class PackageManifest:
    """The small, always-loaded root document — ADR-062 D6.

    Everything a reader needs before deciding what else to load: the version
    axes (D2, via `StorageVersions`), which variants and artifacts exist, and
    (once a writer assigns them) how to find each one's own ref document via
    `variant_ref_relpath`/`artifact_ref_relpath`. It carries no section
    *content* itself, which is exactly what keeps it small enough to load
    unconditionally — D8's "a project comparison loads two manifests... all
    small L0 binary sections, then one matched library pair at a time."

    `variant_refs`/`artifact_refs` embed full records rather than pointers to
    the on-disk `refs/*.json` files D6 describes, because this module owns
    the in-memory model, not a filesystem layout — see the module docstring.
    A future writer that fans this manifest's content out across the D6
    directory tree does so from this one object, using the same
    `variant_ref_relpath`/`artifact_ref_relpath` helpers a reader would use to
    reassemble it.
    """

    versions: StorageVersions = field(default_factory=StorageVersions)
    variant_refs: tuple[VariantRef, ...] = ()
    artifact_refs: tuple[ArtifactRef, ...] = ()
    #: Project-level, cross-artifact objects — ADR-062 D7/A1.4/A1.5: an
    #: instantiation manifest, a shared `BuildSourcePack`/source graph, and
    #: similar evidence belonging to the *project*, not one artifact's own
    #: D8 `sections`. Keyed like `ArtifactRef.sections` (a section-kind
    #: string), but lives once here instead of once per artifact, so
    #: byte-identical shared evidence collapses to one stored object across
    #: every artifact that references it (digest addressing, no extra dedup).
    project_sections: Mapping[str, ObjectRef] = field(default_factory=dict)
    #: ADR-062 D14: names a reader must understand before using this package
    #: for comparison. Written only when non-empty; an unknown name refuses
    #: the package (`wire_extensions.check_must_understand`).
    must_understand: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _instance_of(self.versions, StorageVersions, "versions")
        names = tuple(self.must_understand)
        if not all(isinstance(n, str) and n for n in names):
            raise ValueError("PackageManifest.must_understand must hold names")
        object.__setattr__(self, "must_understand", tuple(sorted(set(names))))

        variants = _row_sequence(self.variant_refs, "variant_refs")
        for index, variant in enumerate(variants):
            _instance_of(variant, VariantRef, f"variant_refs[{index}]")
        variant_ids = [variant.variant_id for variant in variants]
        if len(variant_ids) != len(set(variant_ids)):
            raise ValueError(
                "PackageManifest.variant_refs contains a duplicate variant_id"
            )
        _reject_filesystem_collisions(variant_ids, "variant_id")
        object.__setattr__(
            self,
            "variant_refs",
            tuple(sorted(variants, key=lambda variant: variant.variant_id)),
        )

        artifacts = _row_sequence(self.artifact_refs, "artifact_refs")
        for index, artifact in enumerate(artifacts):
            _instance_of(artifact, ArtifactRef, f"artifact_refs[{index}]")
        artifact_ids = [artifact.artifact_id for artifact in artifacts]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError(
                "PackageManifest.artifact_refs contains a duplicate artifact_id"
            )
        _reject_filesystem_collisions(artifact_ids, "artifact_id")
        known_variant_ids = {variant.variant_id for variant in variants}
        unknown = sorted(
            {artifact.variant_id for artifact in artifacts} - known_variant_ids
        )
        if unknown:
            raise ValueError(
                "PackageManifest.artifact_refs references undeclared "
                f"variant_id(s): {unknown}"
            )
        object.__setattr__(
            self,
            "artifact_refs",
            tuple(sorted(artifacts, key=lambda artifact: artifact.artifact_id)),
        )

        # Membership is stated twice -- an `ArtifactRef.variant_id` pointing
        # up, and a `VariantRef.artifact_ids` listing down -- and nothing
        # above cross-checks one against the other. Checking only that every
        # *listed* id resolves to a matching artifact (variant -> artifact)
        # still missed the reverse: an artifact whose own `variant_id` names
        # a real variant that simply omits it from `artifact_ids`. Either
        # gap serializes a self-contradictory graph, so the two directions
        # are checked as one exact-equality invariant instead of two partial
        # ones: a variant's `artifact_ids` must be *precisely* the set of
        # artifacts whose own `variant_id` names it -- no more, no fewer.
        artifacts_by_id = {artifact.artifact_id: artifact for artifact in artifacts}
        owned_by_variant: dict[str, set[str]] = {
            variant.variant_id: set() for variant in variants
        }
        for artifact in artifacts:
            owned_by_variant[artifact.variant_id].add(artifact.artifact_id)
        for variant in variants:
            declared = set(variant.artifact_ids)
            owned = owned_by_variant[variant.variant_id]
            missing_artifact = sorted(declared - artifacts_by_id.keys())
            if missing_artifact:
                raise ValueError(
                    f"VariantRef {variant.variant_id!r} names artifact_id(s) "
                    f"{missing_artifact}, which are not in artifact_refs"
                )
            if declared != owned:
                raise ValueError(
                    f"VariantRef {variant.variant_id!r}.artifact_ids "
                    f"{sorted(declared)} does not match the artifacts whose own "
                    f"variant_id names it {sorted(owned)}"
                )

        object.__setattr__(
            self,
            "project_sections",
            _validated_sections(self.project_sections, "project_sections"),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"versions": self.versions.to_dict()}
        if self.variant_refs:
            out["variant_refs"] = [variant.to_dict() for variant in self.variant_refs]
        if self.artifact_refs:
            out["artifact_refs"] = [
                artifact.to_dict() for artifact in self.artifact_refs
            ]
        if self.project_sections:
            out["project_sections"] = {
                key: ref.to_dict() for key, ref in self.project_sections.items()
            }
        if self.must_understand:
            out["must_understand"] = list(self.must_understand)
        return out

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PackageManifest:
        _mapping(data, "a package manifest")
        raw_variants = _row_sequence(data.get("variant_refs", ()), "variant_refs")
        raw_artifacts = _row_sequence(data.get("artifact_refs", ()), "artifact_refs")
        raw_project_sections = data.get("project_sections", {})
        _mapping(raw_project_sections, "project_sections")
        return cls(
            versions=StorageVersions.from_dict(data.get("versions", {})),
            variant_refs=tuple(VariantRef.from_dict(row) for row in raw_variants),
            artifact_refs=tuple(ArtifactRef.from_dict(row) for row in raw_artifacts),
            project_sections={
                key: ObjectRef.from_dict(value)
                for key, value in raw_project_sections.items()
            },
            must_understand=tuple(
                _row_sequence(data.get("must_understand", ()), "must_understand")
            ),
        )


@runtime_checkable
class ObjectStore(Protocol):
    """The content-addressed object store abstraction — ADR-062 D7.

    Deliberately narrow: three operations, no notion of compression, atomic
    writes, or physical layout. Those belong to ADR-059's envelope
    (`abicheck/snapshot_io.py`), which a concrete implementation of this
    protocol wraps — this migrated layer may depend only on `model` (see
    `storage/AGENTS.md`'s "Permitted imports"), so it cannot itself import
    `snapshot_io`. A filesystem-backed store lives outside this package.

    `content` is either a value `semantic_digest` accepts (JSON-shaped
    facts) or a raw binary buffer (`bytes`/`bytearray`/`memoryview`, hashed
    via `raw_digest`) -- this package's job is "stores and retrieves bytes
    a caller already produced" (`AGENTS.md`), not just JSON facts (Codex
    review). Either way the digest a caller uses to build an `ObjectRef`
    and the digest the store assigns can never disagree.
    """

    def put(self, content: Any, *, algorithm: str = "sha256") -> str:
        """Store `content`, returning its content digest.

        Storing the same content twice must return the same digest and must
        not create a second copy. `algorithm` is forwarded to
        `semantic_digest`/`raw_digest` as-is (Codex review).
        """
        ...

    def get(self, digest: str) -> Any:
        """The stored object's hash-domain form -- what `digest` addresses.

        For JSON-shaped content, `canonical_form(content)` with the
        reserved root `capture` block removed, matching what
        `semantic_digest` hashed (D3). For a raw payload, the stored bytes
        unchanged. Raises `KeyError` if nothing is stored under `digest`.
        """
        ...

    def has(self, digest: str) -> bool:
        """Whether an object is already stored under `digest`."""
        ...


class InMemoryObjectStore:
    """A process-local `ObjectStore`, addressed exactly the way a real one is.

    Not a stub: `put`/`get`/`has` behave exactly as any conforming store
    must, just without ever touching a filesystem or transport. Useful on
    its own for a one-process comparison that never needs to persist a
    package, and as the fixture every other implementation's contract can be
    checked against.
    """

    def __init__(self) -> None:
        self._objects: dict[str, Any] = {}

    def put(self, content: Any, *, algorithm: str = "sha256") -> str:
        algorithm = _identity_text(algorithm, "algorithm")
        if _is_binary_buffer(content):
            # `canonical_form` rejects a binary buffer, so `raw_digest`
            # hashes it directly; `bytes(content)` copies a `bytearray`/
            # `memoryview`, closing the mutation hazard `get()` guards below.
            payload = bytes(content)
            digest = raw_digest(payload, algorithm=algorithm)
            if digest not in self._objects:
                self._objects[digest] = payload
            return digest
        # Normalize once, then hash and store from that same snapshot -- a second independent traversal of a
        # stateful `Mapping` could digest different content than what gets stored (Codex review). Hashed via
        # `semantic_digest_of_canonical_form`, not `semantic_digest`, since `stripped` is already canonical.
        stripped = strip_capture_metadata(content)
        digest = semantic_digest_of_canonical_form(stripped, algorithm=algorithm)
        if digest not in self._objects:
            self._objects[digest] = stripped
        return digest

    def get(self, digest: str) -> Any:
        digest = _identity_text(digest, "digest")
        try:
            stored = self._objects[digest]
        except KeyError:
            raise KeyError(f"no object stored under digest {digest!r}") from None
        if isinstance(stored, bytes):
            return stored  # immutable already -- no copy needed
        # An isolated copy, not the store's own object -- else a caller could mutate it in place, uncorrectably
        # (Codex review). `stored` is already canonical, so `copy_of_canonical_form`'s plain copy suffices.
        return copy_of_canonical_form(stored)

    def has(self, digest: str) -> bool:
        return _identity_text(digest, "digest") in self._objects
