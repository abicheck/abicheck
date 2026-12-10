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

"""Lightweight binary fingerprinting for rename detection in stripped binaries.

Matches removed against added function symbols by size and, when the dump
recorded one, by code hash (``ElfSymbol.code_hash``, produced by
``extract/elf_code_hash.py``).

This is NOT a reverse-engineering tool — it provides a secondary matching
signal to reduce false "removed + added" churn in symbols-only mode.

Integration point: feed ``RenameCandidate`` results into the diff engine to
convert "removed + added" pairs into "likely renamed" changes.
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FunctionFingerprint:
    """Fingerprint for a single exported function symbol.

    Attributes:
        name: Symbol name (mangled).
        size: st_size from .dynsym (code size in bytes, 0 if unknown).
        code_hash: ``ElfSymbol.code_hash`` (BLAKE2b-128 hex of the code
            bytes), or empty string when the dump did not hash it.
        section_index: ELF section index the symbol resides in.
    """

    name: str
    size: int
    code_hash: str
    section_index: int = 0


@dataclass(frozen=True)
class RenameCandidate:
    """A pair of symbols that likely represent a rename (same code, different name).

    Attributes:
        old_name: Symbol name in the old binary (mangled).
        new_name: Symbol name in the new binary (mangled).
        confidence: Match confidence (0.0–1.0).
            1.0 = identical size AND code hash.
            0.8 = identical size, code hash unavailable.
            0.5 = size within tolerance, code hash differs or unavailable.
        old_fingerprint: Full fingerprint from old binary.
        new_fingerprint: Full fingerprint from new binary.
    """

    old_name: str
    new_name: str
    confidence: float
    old_fingerprint: FunctionFingerprint
    new_fingerprint: FunctionFingerprint


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Minimum symbol size (bytes) to consider for fingerprinting.
# Tiny functions (trampolines, stubs) produce too many false matches.
_MIN_SYMBOL_SIZE = 8

# Maximum relative size difference for fuzzy matching (no code hash).
_SIZE_TOLERANCE_RATIO = 0.05  # 5%

# Upper bound on removed×added pairs before the fuzzy pass (pass 3) is skipped.
# The fuzzy pass requires a *unique* size+name match, so when both the removed
# and added sets are large its O(removed×added) name-similarity scan cannot
# produce reliable matches anyway (everything is ambiguous). Skipping it keeps
# a mass-rename / fully-stripped comparison from blowing up — the exact and
# size-unique passes (1 and 2) still run.
_FUZZY_MAX_PAIRS = 2_000_000


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def match_renamed_functions(
    old_fps: dict[str, FunctionFingerprint],
    new_fps: dict[str, FunctionFingerprint],
    name_filter: Callable[[str, str], bool] | None = None,
    name_keys: Callable[[str], Iterable[Hashable]] | None = None,
) -> list[RenameCandidate]:
    """Find likely renamed functions by matching fingerprints.

    Strategy:
    1. Identify symbols only in old (removed) and only in new (added).
    2. For each removed symbol, find added symbols with matching fingerprint.
    3. Exact match: same size AND same code_hash → confidence 1.0.
    4. Size-only match: same size → confidence 0.8.
    5. Fuzzy match: size within 5% → confidence 0.5.

    A code hash only ever *confirms*: equal hashes mean identical bytes, but
    unequal hashes are no evidence, since a PC-relative displacement changes
    when the same function moves (``extract/elf_code_hash.py``). So differing
    hashes never exclude a size or fuzzy partner.

    Uses a greedy 1:1 matching approach — each symbol matched at most once.
    Confidence values reflect processing order: a symbol matched at 0.8 in
    Pass 2 may have been 1.0 if a competing match had not consumed its
    partner in Pass 1.

    Complexity: Passes 1-2 are O(N) via hash/size indices.  Pass 3 is
    O(N*M) over remaining unmatched symbols — acceptable for typical
    shared libraries (< 10k symbols).

    Matches are returned sorted by confidence (highest first).

    ``name_filter`` (optional): a predicate ``(old_name, new_name) -> bool``
    consulted during candidate *selection* in every pass. When supplied, an
    old symbol only considers new partners the predicate accepts, so an
    implausible same-size symbol cannot greedily consume a partner that a
    plausible rename should claim. Exact (code-hash) matches are filtered
    too: two unrelated stubs can compile to identical bytes.

    ``name_keys`` (optional, only with ``name_filter``): blocking keys for a
    name, with the contract that ``name_filter(a, b)`` is true only when
    ``name_keys(a)`` and ``name_keys(b)`` share a key. Passes 2 and 3 then
    consult the predicate only on same-key partners instead of a whole size
    bucket. The answer is unchanged -- each pass matches only a *unique*
    accepted partner, and every accepted partner shares a key -- but a
    bucket of thousands of same-size template instantiations stops costing
    a predicate call per (removed, added) pair (4.4M calls / 11 s on a
    60-module C++ library).
    """
    old_only = set(old_fps) - set(new_fps)
    new_only = set(new_fps) - set(old_fps)

    if not old_only or not new_only:
        return []

    # Filter out tiny symbols (stubs/trampolines produce false matches)
    old_candidates = {
        name: fp
        for name, fp in old_fps.items()
        if name in old_only and fp.size >= _MIN_SYMBOL_SIZE
    }
    new_candidates = {
        name: fp
        for name, fp in new_fps.items()
        if name in new_only and fp.size >= _MIN_SYMBOL_SIZE
    }

    if not old_candidates or not new_candidates:
        return []

    new_by_size, new_by_hash = _index_new_candidates(new_candidates)
    keyed = (
        _KeyedBuckets(new_by_size, name_keys)
        if name_filter is not None and name_keys is not None
        else None
    )

    used_new: set[str] = set()
    candidates = _match_exact(old_candidates, new_by_hash, used_new, name_filter)
    matched_old = {c.old_name for c in candidates}
    # Pass 2 (size-only) ALWAYS keeps the name predicate: matching a removed
    # symbol to an unrelated same-size added one would mislabel a real
    # removal/addition as a rename and hide an ABI break. The predicate cost is
    # bounded by the size-bucket short-circuit in _match_size, so it stays cheap
    # for the spread-out symbol sizes real libraries have.
    candidates += _match_size(
        old_candidates, new_by_size, used_new, matched_old, name_filter, keyed
    )
    # Pass 3 (fuzzy) is the only O(removed×added) pass and is a low-confidence
    # heuristic, so skip it entirely when the candidate sets are large enough
    # that a *unique* fuzzy match could not be meaningful anyway. Skipping fuzzy
    # only forgoes speculative rename matches — it never hides a break.
    if len(old_candidates) * len(new_candidates) <= _FUZZY_MAX_PAIRS:
        candidates += _match_fuzzy(
            old_candidates, new_by_size, used_new, matched_old, name_filter, keyed
        )

    # Sort by confidence descending
    candidates.sort(key=lambda c: (-c.confidence, c.old_name))
    return candidates


@dataclass(frozen=True, slots=True)
class PartitionedRenameKey:
    """A shared blocking key that matches only across distinct partitions."""

    key: tuple[Hashable, ...]
    partition: str = field(compare=False)


class _KeyedBuckets:
    """Each size bucket's entries, indexed by ``name_keys``, built lazily per
    size: ``partners(size, old_name)`` is the subset of the bucket sharing a
    key with *old_name*, in bucket order -- every entry the name predicate
    could accept, and usually far fewer than the bucket."""

    __slots__ = ("_by_size", "_index", "_keys", "_split")

    def __init__(
        self,
        by_size: dict[int, list[tuple[str, FunctionFingerprint]]],
        name_keys: Callable[[str], Iterable[Hashable]],
    ) -> None:
        self._by_size = by_size
        self._keys = name_keys
        # Per size: plain keys map straight to positions; partitioned keys are
        # indexed by their inner tuple (hashed in C, not by the dataclass) and
        # then by partition, so a lookup can skip its own partition.
        self._index: dict[
            int,
            tuple[
                dict[Hashable, list[int]],
                dict[tuple[Hashable, ...], dict[str, list[int]]],
            ],
        ] = {}
        # A name is looked up once per size bucket; split its keys once.
        self._split: dict[
            str, tuple[tuple[Hashable, ...], tuple[PartitionedRenameKey, ...]]
        ] = {}

    def _split_keys(
        self, name: str
    ) -> tuple[tuple[Hashable, ...], tuple[PartitionedRenameKey, ...]]:
        split = self._split.get(name)
        if split is None:
            keys = set(self._keys(name))
            split = self._split[name] = (
                tuple(k for k in keys if not isinstance(k, PartitionedRenameKey)),
                tuple(k for k in keys if isinstance(k, PartitionedRenameKey)),
            )
        return split

    def partners(
        self, size: int, old_name: str
    ) -> list[tuple[str, FunctionFingerprint]]:
        bucket = self._by_size.get(size)
        if not bucket:
            return []
        index = self._index.get(size)
        if index is None:
            plain: dict[Hashable, list[int]] = {}
            parted: dict[tuple[Hashable, ...], dict[str, list[int]]] = {}
            for pos, (name, _fp) in enumerate(bucket):
                plain_keys, parted_keys = self._split_keys(name)
                for key in plain_keys:
                    plain.setdefault(key, []).append(pos)
                for pkey in parted_keys:
                    parted.setdefault(pkey.key, {}).setdefault(
                        pkey.partition, []
                    ).append(pos)
            index = self._index[size] = (plain, parted)
        plain, parted = index
        positions: set[int] = set()
        plain_keys, parted_keys = self._split_keys(old_name)
        for key in plain_keys:
            entries = plain.get(key)
            if entries:
                positions.update(entries)
        for pkey in parted_keys:
            groups = parted.get(pkey.key)
            if groups:
                blocked = pkey.partition
                for group, entries in groups.items():
                    if group != blocked:
                        positions.update(entries)
        return [bucket[pos] for pos in sorted(positions)]


def _bucket(
    new_by_size: dict[int, list[tuple[str, FunctionFingerprint]]],
    keyed: _KeyedBuckets | None,
    size: int,
    old_name: str,
) -> list[tuple[str, FunctionFingerprint]]:
    """The entries of size bucket *size* worth testing against *old_name*."""
    if keyed is not None:
        return keyed.partners(size, old_name)
    return new_by_size.get(size, [])


def _index_new_candidates(
    new_candidates: dict[str, FunctionFingerprint],
) -> tuple[
    dict[int, list[tuple[str, FunctionFingerprint]]],
    dict[str, list[tuple[str, FunctionFingerprint]]],
]:
    """Build size→candidates and code_hash→candidates indices for fast lookup."""
    new_by_size: dict[int, list[tuple[str, FunctionFingerprint]]] = {}
    new_by_hash: dict[str, list[tuple[str, FunctionFingerprint]]] = {}
    for name, fp in new_candidates.items():
        new_by_size.setdefault(fp.size, []).append((name, fp))
        if fp.code_hash:
            new_by_hash.setdefault(fp.code_hash, []).append((name, fp))
    return new_by_size, new_by_hash


def _match_exact(
    old_candidates: dict[str, FunctionFingerprint],
    new_by_hash: dict[str, list[tuple[str, FunctionFingerprint]]],
    used_new: set[str],
    name_filter: Callable[[str, str], bool] | None = None,
) -> list[RenameCandidate]:
    """Pass 1: exact matches (same size + same code hash, unique match only).

    Identical bytes are not identity: two unrelated stubs can compile to the
    same code, so the name predicate applies here too."""
    out: list[RenameCandidate] = []
    for old_name, old_fp in sorted(old_candidates.items()):
        if not old_fp.code_hash:
            continue
        exact_matches = [
            (n, fp)
            for n, fp in new_by_hash.get(old_fp.code_hash, [])
            if n not in used_new
            and fp.size == old_fp.size
            and (name_filter is None or name_filter(old_name, n))
        ]
        # Only match when unambiguous (one candidate), mirroring passes 2/3
        if len(exact_matches) == 1:
            new_name, new_fp = exact_matches[0]
            out.append(
                RenameCandidate(
                    old_name=old_name,
                    new_name=new_name,
                    confidence=1.0,
                    old_fingerprint=old_fp,
                    new_fingerprint=new_fp,
                )
            )
            used_new.add(new_name)
    return out


def _match_size(
    old_candidates: dict[str, FunctionFingerprint],
    new_by_size: dict[int, list[tuple[str, FunctionFingerprint]]],
    used_new: set[str],
    matched_old: set[str],
    name_filter: Callable[[str, str], bool] | None = None,
    keyed: _KeyedBuckets | None = None,
) -> list[RenameCandidate]:
    """Pass 2: size-only matches (same size, unique among remaining candidates)."""
    out: list[RenameCandidate] = []
    for old_name, old_fp in sorted(old_candidates.items()):
        if old_name in matched_old:
            continue
        # Only a *unique* same-size candidate matches, so stop once a second one
        # is found — this keeps a crowded size bucket from triggering an
        # O(bucket) name-filter scan per old symbol.
        size_matches: list[tuple[str, FunctionFingerprint]] = []
        for n, fp in _bucket(new_by_size, keyed, old_fp.size, old_name):
            if n in used_new:
                continue
            if name_filter is not None and not name_filter(old_name, n):
                continue
            size_matches.append((n, fp))
            if len(size_matches) > 1:
                break
        # Only match if there's exactly one candidate at this size
        # (ambiguous matches are not reliable)
        if len(size_matches) != 1:
            continue
        new_name, new_fp = size_matches[0]
        # 0.8: a size match. Differing code hashes are deliberately not a
        # veto (see the module docstring).
        out.append(
            RenameCandidate(
                old_name=old_name,
                new_name=new_name,
                confidence=0.8,
                old_fingerprint=old_fp,
                new_fingerprint=new_fp,
            )
        )
        used_new.add(new_name)
        matched_old.add(old_name)
    return out


def _fuzzy_partners(
    old_fp: FunctionFingerprint,
    new_by_size: dict[int, list[tuple[str, FunctionFingerprint]]],
    sorted_sizes: list[int],
    used_new: set[str],
    name_filter: Callable[[str, str], bool] | None = None,
    keyed: _KeyedBuckets | None = None,
) -> list[tuple[str, FunctionFingerprint]]:
    """New candidates whose size is within tolerance of ``old_fp`` and unused.

    Only the *populated* candidate sizes inside the tolerance window are
    scanned: a binary search over the pre-sorted size keys picks the window so
    cost depends on the number of candidate sizes, not the symbol's byte size
    (a multi-MB function would otherwise sweep millions of empty sizes). The
    caller only needs to know whether there is exactly one partner, so we stop
    after finding a second.
    """
    partners: list[tuple[str, FunctionFingerprint]] = []
    size = old_fp.size
    if size == 0:
        return partners
    # new sizes satisfying abs(size-new)/max(size,new) <= tol lie within
    # [size*(1-tol), size/(1-tol)]; widen by 1 each way to absorb int rounding.
    lo = int(size * (1 - _SIZE_TOLERANCE_RATIO)) - 1
    hi = int(size / (1 - _SIZE_TOLERANCE_RATIO)) + 1
    left = bisect.bisect_left(sorted_sizes, lo)
    right = bisect.bisect_right(sorted_sizes, hi)
    for s in sorted_sizes[left:right]:
        for new_name, new_fp in _bucket(new_by_size, keyed, s, old_fp.name):
            if new_name in used_new or new_fp.size == 0:
                continue
            if abs(size - new_fp.size) / max(size, new_fp.size) > _SIZE_TOLERANCE_RATIO:
                continue
            # Name similarity is the most expensive gate (demangle + bracket
            # scan), so apply it last — only to size-eligible partners.
            if name_filter is not None and not name_filter(old_fp.name, new_name):
                continue
            partners.append((new_name, new_fp))
            if len(partners) > 1:
                # The caller matches only on a unique partner; two is enough to
                # know it is not unique.
                return partners
    return partners


def _match_fuzzy(
    old_candidates: dict[str, FunctionFingerprint],
    new_by_size: dict[int, list[tuple[str, FunctionFingerprint]]],
    used_new: set[str],
    matched_old: set[str],
    name_filter: Callable[[str, str], bool] | None = None,
    keyed: _KeyedBuckets | None = None,
) -> list[RenameCandidate]:
    """Pass 3: fuzzy size matches (within tolerance, unique match only)."""
    out: list[RenameCandidate] = []
    # Sorted size keys, computed once, so each old symbol's tolerance window is
    # a binary-search slice over populated sizes rather than a dense range.
    sorted_sizes = sorted(new_by_size)
    for old_name, old_fp in sorted(old_candidates.items()):
        if old_name in matched_old or old_fp.size == 0:
            continue
        fuzzy_matches = _fuzzy_partners(
            old_fp, new_by_size, sorted_sizes, used_new, name_filter, keyed
        )
        if len(fuzzy_matches) == 1:
            new_name, new_fp = fuzzy_matches[0]
            out.append(
                RenameCandidate(
                    old_name=old_name,
                    new_name=new_name,
                    confidence=0.5,
                    old_fingerprint=old_fp,
                    new_fingerprint=new_fp,
                )
            )
            used_new.add(new_name)
            matched_old.add(old_name)
    return out
