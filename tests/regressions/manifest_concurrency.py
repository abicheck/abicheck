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

"""Bug classes about *shared mutable state under the release fan-out*.

Its own module for the reason ``manifest_guards.py``/``manifest_report.py``/
``manifest_test_harness.py`` are: ``manifest.py`` sits at its
``architecture/debt.yaml`` ``no_growth`` baseline and is an assembly point
over per-axis entry lists, so a new class goes in a sibling rather than
growing it.

The axis this module names is distinct from ``manifest_performance.py``'s,
which is about how much a concurrent run *costs*. These are about whether a
concurrent run is *correct*: the release fan-out dispatches every member
through a ``ThreadPoolExecutor`` in one address space, so every process-wide
memo, counter and index is shared by construction, and the resulting defects
are invisible to every functional test that runs one comparison at a time.
"""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

__all__ = ["CONCURRENCY_BUG_CLASSES"]


CONCURRENCY_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="concurrency.compound_cache_operation_under_fan_out",
        invariant=(
            "A process-wide memo the release fan-out's worker threads share "
            "must make every *compound* state transition atomic, not merely "
            "every individual container operation. The GIL already makes a "
            "single dict/OrderedDict call atomic, which is exactly why this "
            "class is invisible to inspection and to single-threaded tests: "
            "the defect is always a sequence -- read-then-reorder, "
            "test-then-insert, insert-then-account-then-evict, "
            "compute-then-publish -- where another worker's own correct, "
            "individually-atomic operation lands in the gap. Four "
            "properties follow, and each needs its own assertion because no "
            "one of them implies the others. (1) A cache *read* is a pure "
            "read: it may report a miss, but it may never raise, and it may "
            "never answer anything but the real value for its key -- so a "
            "``KeyError`` from a recency update after a concurrent eviction "
            "is a defect, and catching it and answering an empty result is "
            "not a fix but a second, worse one, because an empty result is "
            "a legitimate cached answer and the two must stay "
            "distinguishable. (2) Accounting is derivable: after any "
            "interleaving, retained-byte totals, entry counts and "
            "reference counts must equal what a fresh derivation from the "
            "entries actually present would produce, which is why the "
            "oracle re-derives them rather than re-running the "
            "implementation's own arithmetic. (3) Expensive work stays "
            "outside the lock and publication is rechecked afterwards: "
            "duplicate computation on simultaneous misses is allowed and "
            "must be *stated*, while duplicate publication is not, since "
            "downstream identity (an ``id()``-keyed token, a 'one pattern "
            "per vocabulary' assumption) depends on a single winner. A "
            "guard for this must observe the mechanism -- that both "
            "configurations genuinely ran concurrently -- not merely that "
            "their outputs agree. (4) A lifecycle reset (``clear``) that "
            "can overlap in-flight work needs a stated contract: here a "
            "generation counter, so a pre-reset computation completes and "
            "serves its caller but is never resurrected into the new "
            "epoch. A run that is correct once is no evidence at all for "
            "this class -- the failure is nondeterministic by nature, so "
            "the regression must *force* the interleaving with barriers or "
            "mapping hooks, and prove it forced it."
        ),
        # `compare/spelling_match_cache.py`'s MATCH_CACHE and
        # VOCABULARY_CACHE are module globals every release member thread
        # reads and writes. `_MatchCache.get` did `_entries.get(key)` and
        # then `_entries.move_to_end(key)` as two steps; a sibling worker's
        # `put` evicted that key in between and the read raised
        # `KeyError((id(pattern), text, start, end))`. Observed on a real
        # six-member oneDAL release comparison, which reported
        # libonedal.so, libonedal_core.so and libonedal_dpc.so as failed
        # with `verdict: ERROR` / `operational: extraction_error` /
        # `scope: incomplete` on one run and completed cleanly on the next.
        # The cache's own test suite -- equivalence, eviction, accounting,
        # immutability -- passed at that revision, because every one of its
        # tests ran on one thread.
        fixed_by=(1336,),
        seed_tests=(
            "tests/test_spelling_match_cache_concurrency.py",
            "tests/test_compare_release_concurrency_integration.py",
        ),
        public_surfaces=("cli",),
        axes={
            "transition": (
                "lookup-then-recency-update",
                "test-then-insert",
                "insert-then-account-then-evict",
                "compute-then-publish",
                "clear-across-in-flight-computation",
            ),
            "cache": ("match", "vocabulary"),
            "result_shape": ("positive", "empty", "oversized-bypass"),
            "workers": ("1", "2", "4", "8"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The workflow-level regression builds a four-member "
                    "compiled C++ release, not the six-member oneDAL bundle "
                    "whose run produced the report. Its members share type "
                    "spellings deliberately so several workers land on the "
                    "same match-cache keys, but its vocabularies are orders "
                    "of magnitude smaller than oneDAL's (whose largest "
                    "compiled alternation is ~3.3M characters), so it "
                    "reaches far less eviction pressure per unit of work "
                    "than the real workload does. The forced-interleaving "
                    "tests do not depend on that scale; the end-to-end "
                    "stability claim does, and remains verified only at "
                    "fixture scale."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
            KnownGap(
                description=(
                    "Only the two type-spelling caches are covered. The "
                    "invariant is stated for any process-wide memo the "
                    "fan-out shares, and no audit of the remaining "
                    "module-global mutable state reachable from a member "
                    "comparison was performed as part of this fix -- so a "
                    "sibling instance of this same class elsewhere in the "
                    "engine would not be caught by these seed tests."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="concurrency.gc_census_beside_live_thread",
        invariant=(
            "A whole-heap GC census (`gc.get_objects()`, "
            "`gc.get_referrers()`) never runs while another Python thread "
            "exists: its result list references a tuple another thread is "
            "still building in `PySequence_Tuple`, whose `_PyTuple_Resize` "
            "then fails its refcount-1 check (`tupleobject.c: bad argument "
            "to internal function`). Every census goes through "
            "`memory_trace.gc_object_count`, which reports `None` instead."
        ),
        fixed_by=(1361, 1478),
        seed_tests=(
            "tests/test_gc_census_thread_safety.py",
            "tests/test_compare_release_concurrency_integration.py",
            "tests/test_mutation_reach_trace.py",
            "tests/test_mutation_test_selection.py",
        ),
        public_surfaces=("cli",),
        axes={
            "census": ("get_objects",),
            "workers": ("1", "4"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The static gate matches `gc.<name>` and `from gc import "
                    "<name>` spellings only; an aliased module (`import gc as "
                    "g`) or a third-party library taking a census is not "
                    "caught."
                ),
                reference="docs/contribute/plans/evidence-entity-model.md",
            ),
        ),
    ),
    BugClass(
        id="concurrency.forked_child_unbounded_reap",
        invariant=(
            "When an earlier side fails, `run_isolated` raises that failure "
            "and leaves no living child, whatever state a later sibling is "
            "in: an abandoned child gets a bounded SIGTERM grace and is then "
            "SIGKILLed. A forked child inherits the parent's Python SIGTERM "
            "handler, which can block on a lock the fork copied held, so "
            "reaping must never depend on SIGTERM alone. A child that is "
            "alive but never answers is waited on for at most the run's "
            "deadline (the 2h default when no budget is stated), then "
            "stopped, and the run exits 5."
        ),
        fixed_by=(1395,),
        seed_tests=(
            "tests/test_side_isolation.py",
            # Every other parent wait on a forked child (EOF join, completed
            # reap, RPM and process-tree post-kill waits) must be bounded too;
            # the AST gate keeps new unbounded waits out of abicheck/.
            "tests/test_forked_child_bounded_reap.py",
            "tests/test_unbounded_wait_gate.py",
            "tests/test_budget_default.py",
        ),
        public_surfaces=("cli",),
        axes={
            "block": ("sleep", "send", "lock"),
            "position": ("1", "2"),
        },
    ),
    BugClass(
        id="concurrency.per_thread_state_in_inherited_context",
        invariant=(
            "State that must be private to one worker thread may not live in "
            "a ContextVar: free-threaded CPython (3.14t+) starts a new "
            "threading.Thread with a copy of the parent's context, so a "
            "value the parent set is visible to every worker. The header-AST "
            "handoff slot was such a ContextVar, letting both compare sides "
            "pop the same parsed AST. The test starts 1, 2 and 4 workers "
            "with an explicitly inherited context (reproducible on any "
            "3.14+ build, not only 3.15t) and asserts each sees an empty "
            "slot and the parent's own entry survives."
        ),
        fixed_by=(1552,),
        seed_tests=(
            "tests/test_ast_memo_slot_thread_context.py",
            "tests/test_dumper_clang.py",
        ),
        axes={"workers": ("1", "2", "4"), "context": ("fresh", "inherited")},
    ),
    BugClass(
        id="concurrency.abandoned_child_outlives_failed_owner",
        invariant=(
            "After an owner fails or is interrupted, no child process it "
            "started stays alive and no thread-budget slot stays held, "
            "whatever the failure type; a successful owner is never "
            "cancelled. The interpreter joins pool workers at exit, so a "
            "parse left running beside a failed dump delays the whole "
            "process by its own length (60 s in the regression test), not "
            "only the failing call."
        ),
        fixed_by=(1596,),
        seed_tests=(
            "tests/test_cancel_token.py",
            "tests/test_header_graph_prefetch.py",
        ),
        public_surfaces=("cli",),
        axes={
            "failure": ("error", "interrupt"),
            "propagation": ("direct", "pool", "uncarried"),
        },
    ),
    BugClass(
        id="concurrency.caller_local_answer_published_to_shared_acquisition",
        invariant=(
            "A request's AST acquisition table serves one value per key to "
            "every consumer, so a value shaped by the leading caller's own "
            "context -- the derived-AST scope's superseded marker, which "
            "tells only the header-graph attach that it took a projection "
            "instead of the tree -- must never be read as a value of the key "
            "by anyone else. A consumer served it takes its own derived form "
            "from the cache entry, or, if it needs the tree, replaces the "
            "marker with a tree; the key's other derived consumers keep "
            "sharing one producer run. Whichever consumer arrives first, and "
            "whether it runs in this process or in a forked side child, a "
            "consumer that needs the tree gets a tree equal to what a "
            "scope-free producer builds, and the derived consumer still gets "
            "its derived form."
        ),
        # `compare` with `--build-info` on an xvec-based library crashed in
        # the forked side child with `'object' object has no attribute
        # 'get'`: the header-graph prefetch led the clang key, its scope
        # took the stored projection, and the castxml vector join waited on
        # the same key and walked the marker. The forwarded exception had
        # neither the child's nor the producer's frames, so the seed test
        # also pins both tracebacks surviving.
        fixed_by=(1811,),
        seed_tests=(
            "tests/test_ast_acquisition_derived_withheld.py",
            # The F5 harness cell: the real `compare` CLI on a castxml
            # vector header with the table on and in reference mode.
            "tests/test_family_f5_derived_ast_sharing.py",
        ),
        public_surfaces=("cli",),
        axes={
            "order": ("derived-first", "tree-first", "tree-waits-on-derived"),
            "execution": ("in-process", "forked-child"),
            "frontend": ("castxml", "clang"),
        },
    ),
    BugClass(
        id="concurrency.lock_held_across_a_wait_for_a_sibling",
        invariant=(
            "Members of one release that share a header tree finish whatever "
            "order their dumps and header graphs start in. A graph holds the "
            "tree's slot until its dump is done, a dump waits for the member "
            "that produces the shared declarations, and that member waits for "
            "its own graph, so a graph that must queue for the slot first "
            "tells its dump not to wait for it. With no queue the dump still "
            "waits, so clang still runs once."
        ),
        fixed_by=(),
        seed_tests=(
            "tests/test_ast_handoff.py",
            "tests/test_l2_ast_acquisition_singleflight.py",
        ),
        public_surfaces=("cli",),
        axes={"members": ("2", "3", "5"), "producer": ("first", "last")},
    ),
    BugClass(
        id="storage.package_gc_or_lock_breaks_a_live_package",
        invariant=(
            "Collecting a ProjectSnapshot package's superseded refs and "
            "objects never removes a file the live manifest names, never "
            "races a publish (it holds the publish lock), never cuts an "
            "in-flight writer's staged or temporary file inside the grace "
            "period, and a writer whose staged object was collected anyway "
            "is refused rather than publishing a dangling reference; on "
            "Windows, writers serialize on msvcrt.locking as on POSIX; a "
            "packed archive member whose stored bytes changed is refused by "
            "its transport digest before anything is unpacked."
        ),
        fixed_by=(1864,),
        seed_tests=(
            "tests/test_package_gc_and_locks.py",
            "tests/test_package_immutable_publication.py",
        ),
        axes={
            "republishes": ("0", "1", "3"),
            "file_age": ("young", "old"),
            "writer": ("published", "crashed-unpublished", "concurrent"),
            "lock_backend": ("fcntl", "msvcrt-simulated", "unsupported"),
            "transport": ("intact", "flipped-byte", "partial-set", "legacy-none"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The msvcrt lock path is exercised against a simulated "
                    "msvcrt on POSIX; real-Windows validation is open."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
)
