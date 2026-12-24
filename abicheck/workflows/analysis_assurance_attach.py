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

"""Attach one comparison's ``AnalysisAssurance`` to its ``DiffResult``.

The two pairwise entry points -- ``checker.compare`` (Tier 1) and
``workflows.compare_classify.classify_resolved_pair`` (Tier 2, the one
classification every scalar ``compare`` route runs) -- had byte-identical
copies of this call. That was survivable while it was three
arguments; it stopped being so once the call had to carry the content-
identity projection too (Codex review, PR #1229): ``analysis_assurance``
sits in ``policy``, which may not import ``storage``
(``architecture/modules.yaml``), so "are these two snapshots the same
persisted content" has to be supplied by a caller that may -- and a caller
that forgets silently falls back to a narrower object-identity answer, with
nothing failing anywhere. One owner in ``workflows`` is where that cannot
happen; ``tests/test_analysis_assurance_content_identity.py`` holds every
remaining call site to the same wiring.
"""

from __future__ import annotations

import dataclasses
from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..checker_types import DiffResult
    from ..model import AbiSnapshot
    from ..model.change import LibraryMetadata

__all__ = [
    "attach_analysis_assurance",
    "attach_build_toolchain",
    "attach_evidence_depths",
    "attach_type_evidence",
]


def attach_analysis_assurance(
    result: DiffResult, old: AbiSnapshot | None, new: AbiSnapshot
) -> None:
    """Compute *result*'s assurance rollup from *old*/*new* and store it.

    The packs are read off the snapshots rather than taken as parameters:
    an out-of-band ``--build-info``/``--sources`` pack is attached onto the
    snapshot before classification, so the depth-capped view carries it.
    """
    from ..compare.debug_vocabulary import in_shared_vocabulary
    from ..compare.l2_evidence import attach_removed_exports
    from ..evidence_depth import embedded_evidence_pack
    from ..policy.analysis_assurance import compute_analysis_assurance
    from ..policy.analysis_assurance._unobserved import (
        COVERAGE_WARNING_DIMENSIONS,
        collect_unobserved,
    )
    from ..storage.snapshot_codec import same_persisted_content

    attach_removed_exports(result, old, new)
    attach_build_toolchain(result, new)
    attach_type_evidence(result, old, new)
    # One registry pass feeds both the rollup and the coverage rows below. It
    # reads the pair as the detectors did: that view states what one side's
    # debug info left open about the other's records.
    unobserved = collect_unobserved(*in_shared_vocabulary(old, new))
    result.analysis_assurance = compute_analysis_assurance(
        result,
        old,
        new,
        unobserved=unobserved,
        # A header-only side's graph stands in as its pack (ADR-063 Phase 10).
        old_pack=embedded_evidence_pack(old) if old is not None else None,
        new_pack=embedded_evidence_pack(new),
        same_content=(
            partial(same_persisted_content, old, new) if old is not None else None
        ),
    )
    # ADR-085 D3 / ADR-079: the unobserved dimensions registered with
    # ``coverage_warning=True`` (template defaults, concepts, export-table
    # reads) are coverage gaps, so every report's coverage-gap rows show the
    # same text the rollup noted -- one registry, not per-gap wiring. Scalar
    # compare can attach twice to one result, so a warning already present is
    # skipped.
    for finding in unobserved:
        if finding.dimension not in COVERAGE_WARNING_DIMENSIONS:
            continue
        warning = finding.reason
        if warning not in result.coverage_warnings:
            result.coverage_warnings.append(warning)


def attach_evidence_depths(
    result: DiffResult, old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Stamp ``old_evidence_depth``/``new_evidence_depth`` onto *result*.

    The evidence depth each side *actually* carries (the gate's
    :func:`~abicheck.evidence_depth.reported_depth_label` rule), read off the
    snapshots' own -- already depth-capped -- ``build_source`` packs.

    Owned here rather than by a front end: the native ``compare`` CLI used to
    be the only route that set these two report fields, so a typed-API
    report and every release member's report carried ``null`` for the
    identical comparison (F2 route-parity harness). Every scalar route now
    reaches it through the one classification core.
    """
    from ..evidence_depth import reported_depth_label

    result.old_evidence_depth = reported_depth_label(old, old.build_source)
    result.new_evidence_depth = reported_depth_label(new, new.build_source)


def attach_build_toolchain(result: DiffResult, new: AbiSnapshot) -> None:
    """Stamp the compiler that built *new* onto *result* (ADR-098 D8).

    The new side is the build consumers will run against, so it is the one a
    knowledge rule's witnessed compiler range is checked against. Here, not in
    ``checker.compare``, so every route that attaches assurance carries it.
    """
    from ..policy.knowledge_predictions import UNKNOWN_TOOLCHAIN, snapshot_toolchain

    toolchain = snapshot_toolchain(new)
    result.build_toolchain = None if toolchain == UNKNOWN_TOOLCHAIN else toolchain


def _side_binary_sha256(
    meta: LibraryMetadata | None, snapshot: AbiSnapshot
) -> str | None:
    """A side's binary identity: its live operand's hash, else the hash its
    stored dump recorded, else unknown."""
    if meta is not None:
        return meta.sha256 or None
    return getattr(snapshot, "binary_sha256", None) or None


def _projection_gaps(snapshot: AbiSnapshot) -> frozenset[str]:
    """The evidence the comparison's projection set aside on one side."""
    return frozenset(getattr(snapshot, "projection_evidence_gaps", ()) or ())


def attach_type_evidence(
    result: DiffResult, old: AbiSnapshot | None, new: AbiSnapshot
) -> None:
    """Stamp ADR-090's per-side type-evidence fact onto *result*.

    Runs on both pairwise entry points (this module's docstring), so a
    typed-API, scalar-CLI and release-member result all carry it. The
    identical-input exemption (D1(c)) matters only when *both* sides lack
    type-level evidence: a one-sided gap means the two inputs differ by
    construction. It is proven by byte-identical binaries: each side's hash
    is its live operand's (``LibraryMetadata.sha256``, set by
    ``compare_classify`` before its own call) or, for a stored dump, the
    ``binary_sha256`` it recorded, so a stored dump of a binary and that
    binary compared live are one input. Equal hashes prove it; with a live
    side, anything else does not. With neither side live, the snapshots'
    evidence identity digest still decides when the hashes do not prove it
    (one is missing, or they differ) -- the identity
    ``note_if_same_binary_compared`` uses -- so a recorded hash only ever
    adds an exemption, never removes one a stored pair had before. A live
    side facing a stored dump that recorded no hash is never proven
    identical.
    """
    from ..model.type_evidence import type_evidence_facts
    from ..storage.snapshot_codec import evidence_identity_digests

    # Recomputed on every attach, from the snapshots this call was given:
    # a cached answer from an earlier attach could describe other inputs.
    facts = type_evidence_facts(old, new)
    if old is not None and facts.old is False and not facts.new:
        old_meta, new_meta = result.old_metadata, result.new_metadata
        old_sha = _side_binary_sha256(old_meta, old)
        new_sha = _side_binary_sha256(new_meta, new)
        if old_sha is not None and old_sha == new_sha:
            identical = True
        elif old_meta is not None or new_meta is not None:
            identical = False
        else:
            # Neither side live and no equal recorded hashes: unequal hashes
            # never override the digest, so two dumps of a rebuild whose
            # extracted facts agree read as they did before the fact existed.
            # ADR-062 D16's *evidence* identity: two dumps of one binary that
            # differ only in `created_at`, dump path or producer order are one
            # input -- the identity `note_if_same_binary_compared` uses too.
            old_digest, new_digest = evidence_identity_digests(old, new)
            identical = old_digest is not None and old_digest == new_digest
        # Equal bytes are one input only when the comparison set the same
        # evidence aside on both sides: a pair projected to a common rung
        # because headers came for one side only (ADR-063's 2026-11-14
        # amendment) records that set-aside on the header side alone, so its
        # effective inputs differ and D1(c) does not exempt it (matrix row 17).
        if identical and _projection_gaps(old) != _projection_gaps(new):
            identical = False
        facts = dataclasses.replace(facts, identical_inputs=identical)
    result.type_evidence = facts
