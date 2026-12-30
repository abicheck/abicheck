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

"""What the match cache retains must be what its budget counts.

Two defects with one shape: something the cache **guarantees** was
advertised rather than enforced.

**Bug class 1 -- unaccounted retention.** A bounded cache reports a
retained-bytes figure that omits an object it keeps alive. A compiled
pattern outlives the *vocabulary* cache entry that compiled it whenever a
match entry still names it, so a budget counting only entry bookkeeping
did not bound retention.

**General invariant**: ``retained_bytes`` is monotone in what is held --
retaining an additional, distinct pattern strictly increases it, releasing
the last reference to a pattern strictly decreases it, and a cleared owner
reports zero. Asserted over generated pattern sizes rather than one
reproduction, against an oracle derived from the pattern texts themselves
and not from the accounting helper under test.

Since the ownership redesign the *owner* of that number is
``_PatternRegistry``, not ``_MatchCache``: a pattern is charged once, by
the one object holding the strong reference, however many vocabulary
entries, match entries and callers name it. The invariant is unchanged;
only who answers it moved. The match cache's own ``retained_bytes`` now
covers strictly what it owns (keys, subject strings, results), which is
what makes "charged once" checkable at all.

**Bug class 3 -- an admission rule that defeats its own budget.** Charging
a *shared* resource as though each holder owned it incrementally made a
pattern larger than one cache's whole budget permanently unadmissible:
every lookup against it recomputed, while the other cache kept that exact
pattern alive, so the refusal released nothing and bought nothing. On a
real oneDAL release comparison this took the match cache from 98.99% to
63.6% hits with 411,232 bypasses, tripling matching time.

**General invariant**: admission must not depend on the size of a resource
this cache does not own. Asserted across pattern sizes spanning both sides
of every byte budget in the module -- a hot lookup is served from cache
regardless of how large its vocabulary is -- with a vacuity guard that the
entry-cost bypasses which *are* about this entry still fire.

**Bug class 2 -- advertised-but-unenforced immutability.** ``__slots__``
bounds which attributes exist; it does not make them read-only. A cached
result tuple is handed to every later reader of the same key, so one
in-place assignment changes what the next consumer sees. Asserted over
every slot, for both set and delete, rather than for the one attribute
that happened to be probed.
"""

from __future__ import annotations

import ast
import pathlib
import sys
from functools import cache

import pytest

from abicheck.compare.spelling_match_cache import (
    MAX_CACHED_RESULT_MATCHES,
    MAX_CACHED_TEXT_CHARS,
    MAX_RETAINED_BYTES,
    SpellingMatch,
    _MatchCache,
    _pattern_bytes,
    _PatternRegistry,
)
from abicheck.compare.spelling_matcher import SpellingMatcher


def _cache() -> tuple[_MatchCache, _PatternRegistry]:
    """A match cache over its *own* pattern owner.

    Injected rather than shared, so these assertions about a budget are
    not silently coupled to whatever the process-wide caches happen to
    hold when the suite runs in a different order.
    """
    registry = _PatternRegistry()
    return _MatchCache(registry), registry


@cache
def _pattern(n_spellings: int, width: int = 24) -> SpellingMatcher:
    """A compiled literal alternation of *n_spellings* distinct spellings.

    Memoized because the 120,000-spelling case is built by both the
    parametrized admission sweep and its vacuity guard, and that alternation
    is 1.74M characters costing ~1.4 s to compile -- paid twice on every
    fast unit run for no added coverage.

    Sharing the compiled pattern is safe here precisely because of what this
    module tests: ``_cache()`` hands every test its own ``_MatchCache`` and
    ``_PatternRegistry``, so per-test accounting and eviction state stay
    isolated. The matcher itself is immutable and carries no
    cache state -- the registry keys on it, it does not key on the registry.
    """
    words = [f"Sym{i:0{width}d}" for i in range(n_spellings)]
    return SpellingMatcher(words)


def _text_bytes(matcher: SpellingMatcher) -> int:
    """The characters of the vocabulary *matcher* keeps alive."""
    return sum(map(len, matcher._words))


def _measured(matcher: SpellingMatcher) -> int:
    """Bytes of everything the matcher holds, a shared object once."""
    held = [matcher, matcher._words, matcher._prefix_of, matcher._firsts]
    held += [matcher._starts, matcher._starts.pattern]
    held += [*matcher._words, *matcher._firsts]
    return sum(map(sys.getsizeof, {id(o): o for o in held}.values()))


def _match(text: str = "T") -> tuple[SpellingMatch, ...]:
    return (SpellingMatch(text, 0, len(text)),)


class TestRetainedBytesCountsRetainedPatterns:
    """Bug class 1, restated for the owner that now answers it."""

    @pytest.mark.parametrize("n_spellings", [1, 8, 64, 512, 2048])
    def test_retaining_a_pattern_increases_the_reported_budget(
        self, n_spellings
    ) -> None:
        """The invariant across sizes, not one reproduction."""
        cache, registry = _cache()
        pattern = _pattern(n_spellings)
        before = registry.retained_bytes
        cache.put((cache.token_for(pattern), "t", 0, 1), _match(), pattern)
        after = registry.retained_bytes

        # Oracle: derived from the pattern text now held alive, not from
        # the accounting helper under test.
        assert after - before >= _text_bytes(pattern), (
            "retained bytes grew by less than the pattern text it now holds"
        )

    def test_each_distinct_pattern_is_counted_once_and_only_once(self) -> None:
        """Many entries over one pattern must not multiply-count it."""
        cache, registry = _cache()
        pattern = _pattern(256)
        cache.put((cache.token_for(pattern), "t0", 0, 1), _match(), pattern)
        after_first = registry.retained_bytes
        for i in range(1, 25):
            cache.put((cache.token_for(pattern), f"t{i}", 0, 1), _match(), pattern)
        assert registry.retained_bytes == after_first, (
            "a shared pattern was charged again per entry"
        )
        # ...and the entries themselves are charged, to the cache that owns
        # them. Without this the assertion above passes for a cache that
        # stored nothing at all.
        assert len(cache) == 25
        assert cache.retained_bytes > 0

    def test_a_pattern_shared_by_both_caches_is_charged_once(self) -> None:
        """The specific double-charge the redesign removes.

        A vocabulary entry and a match entry naming one pattern is the
        ordinary production state, and it must cost one pattern, not two.
        """
        registry = _PatternRegistry()
        cache = _MatchCache(registry)
        pattern = _pattern(256)
        registry.acquire(pattern, holder="vocabulary")
        charged_once = registry.retained_bytes
        cache.put((cache.token_for(pattern), "t", 0, 1), _match(), pattern)
        assert registry.retained_bytes == charged_once
        assert charged_once >= _text_bytes(pattern)

    def test_distinct_patterns_each_join_the_budget(self) -> None:
        cache, registry = _cache()
        patterns = [_pattern(128) for _ in range(6)]
        # Distinct objects with distinct texts, so no token can coincide.
        patterns = [
            SpellingMatcher([*p._words, f"Tail{i}"]) for i, p in enumerate(patterns)
        ]
        seen = []
        for i, pattern in enumerate(patterns):
            cache.put((cache.token_for(pattern), f"t{i}", 0, 1), _match(), pattern)
            seen.append(registry.retained_bytes)
        assert seen == sorted(seen), "budget did not grow monotonically"
        assert seen[-1] >= sum(_text_bytes(p) for p in patterns)

    def test_releasing_the_last_entry_releases_the_pattern_cost(self) -> None:
        cache, registry = _cache()
        pattern = _pattern(512)
        cache.put((cache.token_for(pattern), "t", 0, 1), _match(), pattern)
        assert registry.retained_bytes > 0
        cache.clear()
        assert cache.retained_bytes == 0
        assert registry.retained_bytes == 0
        assert len(cache) == 0
        assert len(registry) == 0

    def test_a_pattern_still_held_by_the_other_cache_is_not_released(self) -> None:
        """Refcounting, not last-writer-wins.

        Releasing the match cache's reference while a vocabulary entry still
        names the pattern must keep it charged -- it is still retained. The
        symmetric error (dropping it) would under-report retention exactly
        the way bug class 1 did.
        """
        registry = _PatternRegistry()
        cache = _MatchCache(registry)
        pattern = _pattern(256)
        registry.acquire(pattern, holder="vocabulary")
        cache.put((cache.token_for(pattern), "t", 0, 1), _match(), pattern)
        held = registry.retained_bytes
        cache.clear()
        assert registry.retained_bytes == held, (
            "pattern released while the vocabulary cache still referenced it"
        )
        registry.release(id(pattern), holder="vocabulary")
        assert registry.retained_bytes == 0

    def test_eviction_returns_the_budget_to_its_starting_point(self) -> None:
        """Round-trip oracle: put-then-evict everything must net to zero.

        Catches a sign/asymmetry error in the acquire/release pair that a
        one-directional test cannot -- an implementation that added pattern
        cost on acquire and forgot it on release would pass every "grows"
        assertion above and leak the budget upward forever.
        """
        import abicheck.compare.spelling_match_cache as mod

        cache, registry = _cache()
        start = registry.retained_bytes
        patterns = [
            SpellingMatcher([f"Alpha{i}", f"Beta{i}", f"Gamma{i}"]) for i in range(12)
        ]
        for i, pattern in enumerate(patterns):
            cache.put((cache.token_for(pattern), f"text-{i}", 0, 4), _match(), pattern)
        assert registry.retained_bytes > start
        # Force eviction of everything by shrinking the entry cap.
        original = mod.MAX_ENTRIES
        try:
            mod.MAX_ENTRIES = 0
            cache.put(
                (cache.token_for(patterns[0]), "flush", 0, 1), _match(), patterns[0]
            )
        finally:
            mod.MAX_ENTRIES = original
        assert len(cache) == 0
        assert cache.retained_bytes == start
        assert registry.retained_bytes == start

    def test_dropping_a_pattern_releases_every_entry_naming_it(self) -> None:
        """Coordinated eviction: the owner and the results go together."""
        cache, registry = _cache()
        pattern = _pattern(64)
        other = SpellingMatcher(["Unrelated"])
        for i in range(10):
            cache.put((cache.token_for(pattern), f"t{i}", 0, 1), _match(), pattern)
        cache.put((cache.token_for(other), "keep", 0, 1), _match(), other)
        assert cache.drop_pattern(id(pattern)) == 10
        assert len(cache) == 1
        assert not registry.is_held(id(pattern)), "pattern outlived its last entry"
        assert registry.is_held(id(other)), "unrelated pattern was dropped"


class TestAdmissionDoesNotDependOnPatternSize:
    """Bug class 3: a shared resource's size must not veto admission.

    The regression guard for the measured oneDAL defect. Stated as the
    invariant over the whole size range rather than as the one vocabulary
    that reproduced it, since the defect was a *rule* (charge the shared
    pattern as this entry's incremental cost) and not a threshold.
    """

    @pytest.mark.parametrize("n_spellings", [1, 16, 256, 4096, 20_000, 120_000])
    def test_a_hot_lookup_is_reused_at_every_vocabulary_size(self, n_spellings) -> None:
        """The whole point: repeated lookups hit, however big the vocabulary.

        120,000 spellings make a matcher well past the 8 MiB match budget --
        the shape that was once permanently bypassed. The oracle is the cache's own hit counter
        against a known number of repeats, not a byte figure derived from
        the accounting being exercised.
        """
        cache, _registry = _cache()
        pattern = _pattern(n_spellings)
        cache.put((cache.token_for(pattern), "hot-text", 0, 8), _match(), pattern)
        for _ in range(50):
            assert cache.get((cache.token_for(pattern), "hot-text", 0, 8)) is not None
        assert cache.hits == 50
        assert cache.bypasses == 0, (
            f"{n_spellings} spellings: admission was refused on pattern size"
        )

    def test_the_oversized_pattern_case_specifically_exceeds_the_budget(self) -> None:
        """Vacuity guard for the parametrization above.

        Without this, every case could sit *under* the budget and the sweep
        would assert nothing about the defect -- passing equally against the
        buggy implementation. Pins that the largest case really does cross
        the line that used to veto it.
        """
        pattern = _pattern(120_000)
        assert _pattern_bytes(pattern) > MAX_RETAINED_BYTES

    @pytest.mark.parametrize(
        ("text_len", "n_matches", "counter"),
        [
            (MAX_CACHED_TEXT_CHARS + 1, 1, "bypass_text_too_long"),
            (4, MAX_CACHED_RESULT_MATCHES + 1, "bypass_too_many_matches"),
        ],
    )
    def test_the_entry_cost_bypasses_still_fire(
        self, text_len, n_matches, counter
    ) -> None:
        """Vacuity guard: removing one bypass must not have removed all three.

        These two are genuinely about *this entry's* own cost -- an enormous
        subject string, a pathological nesting result -- and stay. Each is
        checked through its own named counter, so a change that collapsed
        them into one would fail here.
        """
        cache, _registry = _cache()
        pattern = _pattern(8)
        matches = tuple(SpellingMatch("T", i, i + 1) for i in range(n_matches))
        cache.put(
            (cache.token_for(pattern), "x" * text_len, 0, text_len), matches, pattern
        )
        assert len(cache) == 0
        assert cache.bypasses == 1
        assert getattr(cache, counter) == 1


class TestSpellingMatchIsGenuinelyImmutable:
    @pytest.mark.parametrize("slot", ["_text", "_start", "_end"])
    def test_no_slot_can_be_reassigned(self, slot) -> None:
        match = SpellingMatch("std::vector", 4, 15)
        with pytest.raises(AttributeError):
            setattr(match, slot, "mutated")

    @pytest.mark.parametrize("slot", ["_text", "_start", "_end"])
    def test_no_slot_can_be_deleted(self, slot) -> None:
        match = SpellingMatch("std::vector", 4, 15)
        with pytest.raises(AttributeError):
            delattr(match, slot)

    def test_a_new_attribute_cannot_be_attached(self) -> None:
        match = SpellingMatch("std::vector", 4, 15)
        with pytest.raises(AttributeError):
            match.extra = 1

    def test_a_cached_result_survives_an_attempted_mutation(self) -> None:
        """The invariant that actually matters: the next reader sees the same thing."""
        cache, _registry = _cache()
        pattern = _pattern(8)
        key = (cache.token_for(pattern), "std::vector<int>", 0, 16)
        cache.put(key, (SpellingMatch("std::vector", 0, 11),), pattern)

        first = cache.get(key)
        assert first is not None
        with pytest.raises(AttributeError):
            first[0]._text = "corrupted"

        second = cache.get(key)
        assert second is not None
        assert second[0].group() == "std::vector"
        assert second[0].start() == 0
        assert second[0].end() == 11

    def test_the_read_api_still_works(self) -> None:
        """Vacuity guard: immutability must not have broken construction/reads."""
        match = SpellingMatch("std::vector", 4, 15)
        assert match.group() == "std::vector"
        assert match.start() == 4
        assert match.end() == 15
        assert match == SpellingMatch("std::vector", 4, 15)
        assert hash(match) == hash(SpellingMatch("std::vector", 4, 15))


class TestThePatternEstimatorTracksRealPatterns:
    """The per-pattern cost is calibrated, and must not silently drift back.

    **Bug class.** A budget constant reasoned from first principles ("a
    str plus about twice the text") rather than measured, guarding a
    resource the program is already short of. Erring low is the failure
    that matters: the budget's whole job is to bound growth, so an
    estimate under the truth lets the cache retain more than it is
    allowed to while reporting that it did not. The original 6 undercount
    the six real vocabularies a oneDAL comparison compiles by a stable
    1.46-1.51x.

    **General invariant**: for boundary-anchored alternations built the
    way production builds them, across vocabulary sizes spanning three
    orders of magnitude, the estimate is at least the measured retention
    and within a small factor of it. The oracle is `sys.getsizeof` of the
    real compiled pattern and its source text -- not the estimator's own
    arithmetic, and not a recorded number from one vocabulary.
    """

    @pytest.mark.parametrize(
        "shape", ["ns{m}::detail::v1::Type{i:06d}", "Owner{i:06d}::T"]
    )
    @pytest.mark.parametrize("n_spellings", [8, 64, 512, 4096, 16384])
    def test_the_estimate_is_not_below_measured_retention(
        self, n_spellings, shape
    ) -> None:
        """Across three orders of magnitude of vocabulary size."""
        from abicheck.compare.spelling_match_cache import _pattern_bytes
        from abicheck.compare.spelling_pattern import compile_spelling_pattern

        # Spellings shaped like the real ones: qualified, varied length.
        spellings = [
            shape.format(i=i, m=i % 7) + ("<int>" if i % 3 else "")
            for i in range(n_spellings)
        ]
        pattern = compile_spelling_pattern(spellings)
        assert pattern is not None
        measured = _measured(pattern)
        estimate = _pattern_bytes(pattern)
        assert estimate >= measured, (
            f"{n_spellings} spellings: estimate {estimate:,} is BELOW measured "
            f"{measured:,}; the budget would under-count what it retains"
        )

    def test_the_estimate_is_not_wildly_above_measured_either(self) -> None:
        """Vacuity guard: an absurdly large constant would pass the test above.

        A per-spelling charge of a megabyte satisfies "not
        below measured" for every input while making the budget refuse to
        cache anything, so the lower bound alone does not pin the value.
        """
        from abicheck.compare.spelling_match_cache import _pattern_bytes
        from abicheck.compare.spelling_pattern import compile_spelling_pattern

        spellings = [f"ns::Type{i:06d}" for i in range(4096)]
        pattern = compile_spelling_pattern(spellings)
        assert pattern is not None
        measured = _measured(pattern)
        assert _pattern_bytes(pattern) <= measured * 4


class TestClearReturnsExactlyTheHandlesItTook:
    """One handle per token, so one release per token — not one per entry.

    **Bug class.** Acquire and release counted in different units. ``_retain``
    takes a single registry handle when a token's *first* entry arrives, while
    ``_entries_per_token`` counts *entries*; a ``clear`` that released per
    entry therefore returned handles it never took.

    Invisible on the production path, which has exactly one ``_MatchCache``:
    the registry floors its counts at zero, so the surplus releases are
    absorbed. It becomes real corruption the moment two caches share a
    registry — the surplus consumes the *other* cache's handle and frees a
    pattern that cache still has entries for. That is also precisely the
    configuration these tests use, which is why the invariant is asserted
    here rather than left to the single-cache case that cannot show it.

    **General invariant**: for any distribution of entries over tokens, and
    for any number of caches sharing one registry, clearing one cache leaves
    every *other* cache's tokens still held. Swept over entry counts on both
    sides, since the defect only appears once a cache holds more than one
    entry for a token.
    """

    @pytest.mark.parametrize("entries_in_a", [1, 2, 5])
    @pytest.mark.parametrize("entries_in_b", [1, 3])
    def test_clearing_one_cache_leaves_another_cache_s_pattern_held(
        self, entries_in_a, entries_in_b
    ) -> None:
        registry = _PatternRegistry()
        first = _MatchCache(registry)
        second = _MatchCache(registry)
        pattern = _pattern(16)
        token = first.token_for(pattern)
        for i in range(entries_in_a):
            first.put((token, f"a{i}", 0, 1), _match(), pattern)
        for i in range(entries_in_b):
            second.put((token, f"b{i}", 0, 1), _match(), pattern)

        # One handle each, however many entries each holds.
        assert registry.reference_counts()[token] == (0, 2)

        first.clear()
        assert len(second) == entries_in_b, "the other cache lost entries"
        assert registry.is_held(token), (
            "clearing one cache freed a pattern the other still has entries for"
        )
        assert registry.reference_counts()[token] == (0, 1)

        second.clear()
        assert not registry.is_held(token), "the last handle was never returned"

    def test_clear_is_idempotent_against_the_registry(self) -> None:
        """Vacuity guard: a `clear` that released *nothing* would also pass
        the assertions above, and would leak instead. Clearing twice must
        return the handles once and then do nothing."""
        registry = _PatternRegistry()
        cache = _MatchCache(registry)
        pattern = _pattern(16)
        token = cache.token_for(pattern)
        for i in range(4):
            cache.put((token, f"t{i}", 0, 1), _match(), pattern)
        assert registry.is_held(token)
        cache.clear()
        assert not registry.is_held(token), "clear did not return its handle"
        cache.clear()
        assert len(registry) == 0


class TestTokenAccountingHoldsWhereThereIsNoTokenToAccountFor:
    """Both caches must survive the states where a token is simply absent.

    **Bug class**, and the one this PR already produced once: acquire and
    release counted in different units (see
    ``TestClearReturnsExactlyTheHandlesItTook``). Its two remaining shapes are
    the *absent* token rather than the miscounted one —

    * releasing a token this cache never retained, and
    * evicting a vocabulary entry that carries no token at all, which is a
      genuinely reachable state because ``compile_fn`` may answer ``None``
      and a ``None`` entry is cached without a handle.

    Neither may touch the registry, because the registry is shared: a spurious
    release consumes some *other* holder's handle and frees a pattern that
    holder is still using. Asserted against a second live holder rather than
    against "it did not crash", since an under-release only becomes visible
    once someone else is holding the same pattern.
    """

    def test_releasing_a_token_this_cache_never_retained_is_a_no_op(self) -> None:
        registry = _PatternRegistry()
        holder = _MatchCache(registry)
        stranger = _MatchCache(registry)
        pattern = _pattern(16)
        token = holder.token_for(pattern)
        holder.put((token, "held", 0, 1), _match(), pattern)
        assert registry.reference_counts()[token] == (0, 1)

        # `stranger` has no entry for this token, so it owes no handle.
        stranger._release(token)

        assert registry.is_held(token), (
            "a cache released a handle it never took, freeing another's pattern"
        )
        assert registry.reference_counts()[token] == (0, 1)
        # And the real holder can still return its own handle exactly once.
        holder.clear()
        assert not registry.is_held(token)

    @pytest.mark.parametrize("real_every", [1, 2, 5])
    def test_registry_handles_always_equal_the_tokened_entries_cached(
        self, real_every
    ) -> None:
        """The invariant eviction order cannot perturb.

        A first draft of this test asserted that one specific real entry
        survived a flood of untokened ones, and failed: eviction is LRU, so
        the oldest entry goes first and that was the real one — whose handle
        was then correctly released. That made the *test* wrong, not the
        code, and pinning "this entry survives" would have been pinning the
        eviction order rather than the accounting.

        What must hold for any interleaving is the accounting identity: the
        registry holds exactly one vocabulary handle per cached entry that
        carries a token, and none for the entries that do not. An untokened
        entry passing through eviction must move neither number.
        """
        from abicheck.compare.spelling_match_cache import (
            MAX_CACHED_VOCABULARIES,
            _VocabularyCache,
        )

        registry = _PatternRegistry()
        cache = _VocabularyCache(registry)

        for i in range(MAX_CACHED_VOCABULARIES * 2):
            if i % real_every == 0:
                # A distinct pattern per entry: `_pattern` is `lru_cache`d,
                # so reusing it would give every entry one shared token and
                # collapse the identity below to "1 == 1".
                cache.get_or_compile(
                    {f"real{i}"},
                    lambda _key, n=i: SpellingMatcher([f"real{n}" + "a" * 16]),
                )
            else:
                assert cache.get_or_compile({f"none{i}"}, lambda _key: None) is None

        assert cache.evictions > 0, (
            "vacuity guard: no eviction ran, so the untokened branch never "
            "executed and this test asserts nothing"
        )
        tokened = sum(1 for value in cache._entries.values() if value is not None)
        assert tokened, (
            "vacuity guard: no tokened entry survived, so the identity below "
            "reduces to 0 == 0 and would hold against any accounting"
        )
        # Token *identity*, not a count. A count-based identity nets out:
        # a mutation that released some other entry's handle on each
        # untokened eviction still balanced, because each later real entry
        # acquired a fresh one. Which tokens are held is what cannot net out.
        held_vocabulary_tokens = {
            token
            for token, (held, _match_held) in registry.reference_counts().items()
            if held
        }
        assert held_vocabulary_tokens == set(cache._tokens.values()), (
            "the registry's vocabulary handles name a different set of tokens "
            "than the cache's own token map"
        )
        cache.clear()
        assert len(registry) == 0, "clear did not return every vocabulary handle"


class TestARetiredVocabularyTakesItsMatchResultsWithIt:
    """A dead reference must not pin a live pattern's bytes.

    **Bug class**: a budget enforced on one quantity while a *different*,
    much larger quantity is what the retained object actually costs — the
    same shape as the admission defect this PR exists to fix, in a second
    place. The match cache is bounded by its *result* bytes; a compiled
    alternation is orders of magnitude larger than any result keyed on it.
    So an entry that can never be looked up again — its key names a token
    only the vocabulary cache hands out, and that vocabulary is gone —
    keeps the whole pattern charged to the registry.

    Measured before the fix: forty retired members left 13 KB of results
    pinning **287 MiB** of patterns, past the registry's 256 MiB budget,
    whereupon vocabulary eviction began discarding *live* vocabularies
    hunting for space it could never recover and collapsed the cache to a
    single entry — recompiling every member's vocabulary from scratch,
    which is precisely the regression this branch set out to remove.

    **General invariant**: for any number of retired vocabularies, the
    registry retains only what the *live* ones need. Stated over a sweep of
    member counts rather than the forty that reproduced it, and asserted as
    a bound derived from the live set rather than a pinned constant.
    """

    @staticmethod
    def _vocabulary(index: int) -> SpellingMatcher:
        """One member's vocabulary: distinct per member, so each takes its
        own registry token rather than sharing one."""
        return SpellingMatcher([f"s{index}_{i}_{'x' * 40}" for i in range(50)])

    @pytest.fixture
    def tight_budget(self, monkeypatch) -> None:
        """Apply the budget pressure at a scale the test can afford.

        The defect is about *pressure*, not about absolute megabytes:
        reproducing it with real 7 MiB alternations meant compiling forty
        of them, which is slow enough to discourage sweeping. Lowering the
        budget instead reaches the identical eviction path — and the
        production-scale reproduction is recorded in this class's own
        docstring, so the real numbers are not lost by testing it cheaply.
        """
        monkeypatch.setattr(
            "abicheck.compare.spelling_pattern_registry.MAX_PATTERN_BYTES", 40_000
        )

    @pytest.mark.parametrize("members", [2, 8, 30])
    @pytest.mark.usefixtures("tight_budget")
    def test_retiring_a_vocabulary_frees_what_only_it_was_holding(
        self, members
    ) -> None:
        from abicheck.compare.spelling_match_cache import _VocabularyCache

        registry = _PatternRegistry()
        matches = _MatchCache(registry)
        vocabularies = _VocabularyCache(registry, matches)

        for n in range(members):
            pattern = self._vocabulary(n)
            vocabularies.get_or_compile({f"member{n}"}, lambda _key, p=pattern: p)
            # One tiny result per member: the match cache's own budget
            # barely moves, which is the whole point.
            matches.put(
                (matches.token_for(pattern), f"text{n}", 0, 1),
                (SpellingMatch("a", 0, 1),),
                pattern,
            )

        live_tokens = set(vocabularies._tokens.values())
        held_tokens = set(registry.reference_counts())
        assert held_tokens == live_tokens, (
            "the registry is holding patterns no live vocabulary needs — "
            f"{len(held_tokens - live_tokens)} retired one(s) still pinned"
        )
        assert not registry.over_budget(), (
            "retired vocabularies pushed the registry over its byte budget"
        )

    @pytest.mark.usefixtures("tight_budget")
    def test_the_sweep_actually_retires_something(self) -> None:
        """Vacuity guard. With no eviction, nothing is retired and the
        assertions above hold trivially against a broken implementation."""
        from abicheck.compare.spelling_match_cache import _VocabularyCache

        registry = _PatternRegistry()
        matches = _MatchCache(registry)
        vocabularies = _VocabularyCache(registry, matches)
        for n in range(30):
            pattern = self._vocabulary(n)
            vocabularies.get_or_compile({f"member{n}"}, lambda _key, p=pattern: p)
            matches.put(
                (matches.token_for(pattern), f"text{n}", 0, 1),
                (SpellingMatch("a", 0, 1),),
                pattern,
            )
        assert vocabularies.evictions > 0, "no vocabulary was ever retired"
        assert matches.evictions > 0, (
            "no match entry was dropped, so the retirement path never ran"
        )

    def test_the_shared_caches_are_wired_together(self) -> None:
        """The fix is a wiring, so the wiring is the thing that can rot.

        An isolated `_VocabularyCache` deliberately defaults to *no* sink —
        a test instance must not reach into the production match cache — so
        the default is the unfixed behaviour and only the module's own
        singletons carry the fix. That makes "someone constructed
        VOCABULARY_CACHE without its match cache" a silent regression
        unless it is asserted here.
        """
        from abicheck.compare.spelling_match_cache import (
            MATCH_CACHE,
            VOCABULARY_CACHE,
        )

        assert VOCABULARY_CACHE._match_cache is MATCH_CACHE


class TestTheRegistryCountsTheTwoHolderKindsSymmetrically:
    """A primitive-level test of the registry's own contract.

    `reference_counts()` reports the two holder kinds separately precisely so
    a leak can be attributed to the cache that caused it, which only works if
    each kind is counted independently and identically. The repeat-acquire
    path is the one place that could silently diverge — it is written as an
    if/else on the holder string, so a typo or a copied line would credit the
    wrong kind — and the vocabulary half of it had no test, because
    production has a single vocabulary cache and so never takes a second
    vocabulary handle on one pattern.

    Stated over both kinds and both orders rather than the one uncovered
    branch, since "the two are symmetric" is the actual contract.
    """

    @pytest.mark.parametrize("first", ["vocabulary", "match"])
    @pytest.mark.parametrize("second", ["vocabulary", "match"])
    def test_two_handles_are_counted_under_the_kinds_that_took_them(
        self, first, second
    ) -> None:
        registry = _PatternRegistry()
        pattern = _pattern(16)

        token = registry.acquire(pattern, holder=first)
        assert registry.acquire(pattern, holder=second) == token, (
            "one pattern must keep one token however many handles it carries"
        )

        expected = (
            [first, second].count("vocabulary"),
            [first, second].count("match"),
        )
        assert registry.reference_counts()[token] == expected
        assert len(registry) == 1, "a second handle registered a second pattern"

        # And each kind gives back exactly what it took.
        registry.release(token, holder=first)
        assert registry.is_held(token), "the pattern was freed with a handle live"
        registry.release(token, holder=second)
        assert not registry.is_held(token), "the last handle was not returned"


class TestRetirementIsAtomicWithPublication:
    """Retiring a vocabulary must not be able to delete a *live* entry.

    **Bug class**: a deferred cleanup keyed on an identifier that can be
    recycled. A token here is an ``id()``. Releasing a vocabulary's registry
    handle can drop the last reference, whereupon the pattern is collectable
    and its address is free to be reused — so a `get_or_compile` publishing
    in the window between "decided to retire T" and "dropped T's match
    entries" can be handed that same token, and the deferred drop then
    deletes *its* entries. The cost is a recomputation rather than a wrong
    answer, which is precisely the recomputation this change exists to stop.

    The first implementation deferred retirement until after the lock was
    released and justified it with "a retired token is retired for good".
    That claim was false for the reason above, which is why the invariant is
    asserted here rather than left to a docstring.

    Both tests are structural. The race needs a GC and an allocator to
    cooperate inside a microsecond window, so a behavioural test for it
    would be the vacuous kind this repository documents at length — it
    would pass against the broken version and prove nothing.
    """

    @staticmethod
    def _vocabulary_cache_ast() -> ast.ClassDef:
        import abicheck.compare.spelling_match_cache as smc

        tree = ast.parse(pathlib.Path(smc.__file__).read_text())
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == "_VocabularyCache":
                return node
        raise AssertionError("_VocabularyCache not found")

    def test_every_retirement_happens_under_the_lock(self) -> None:
        cls = self._vocabulary_cache_ast()
        calls_outside: list[str] = []
        calls_inside = 0
        for fn in [f for f in cls.body if isinstance(f, ast.FunctionDef)]:
            guarded: set[int] = set()
            for node in ast.walk(fn):
                if isinstance(node, ast.With):
                    for inner in ast.walk(node):
                        guarded.add(id(inner))
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "_retire_tokens"
                ):
                    if id(node) in guarded:
                        calls_inside += 1
                    else:
                        calls_outside.append(fn.name)
        assert calls_inside >= 2, (
            "vacuity guard: fewer than the two known retirement call sites "
            f"({calls_inside}) were found under a lock, so this test may be "
            "matching nothing"
        )
        assert not calls_outside, (
            "_retire_tokens is reached outside the cache's lock in "
            f"{calls_outside} — retirement would not be atomic with "
            "publication, and a recycled id() could delete a live entry"
        )

    def test_no_match_cache_method_reaches_the_vocabulary_cache(self) -> None:
        """The precondition the vocabulary -> match lock order rests on.

        Holding the vocabulary lock while taking the match lock is only safe
        while no path runs the other way. Nothing enforces that but this.
        """
        import abicheck.compare.spelling_match_cache as smc

        tree = ast.parse(pathlib.Path(smc.__file__).read_text())
        match_cls = next(
            n
            for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "_MatchCache"
        )
        offenders = []
        for fn in [f for f in match_cls.body if isinstance(f, ast.FunctionDef)]:
            for node in ast.walk(fn):
                name = None
                if isinstance(node, ast.Name):
                    name = node.id
                elif isinstance(node, ast.Attribute):
                    name = node.attr
                if name and ("vocabular" in name.lower() or "VOCABULARY" in name):
                    offenders.append(f"{fn.name}: {name}")
        assert not offenders, (
            "a _MatchCache method reaches the vocabulary cache "
            f"({offenders}) — that closes the lock-order cycle and can "
            "deadlock against _retire_tokens"
        )
