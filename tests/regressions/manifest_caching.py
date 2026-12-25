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

"""Bug classes about caches serving something other than the real answer.

A sibling of `manifest_performance.py`, and deliberately not part of it: the
classes there produce the right answer and the defect is its cost, while a
cache defect produces the *wrong* answer, or none, and is usually silent.
Invalidation, schema drift and "did the cheap path actually run" are one
subject; how often correct work is repeated is another.
"""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

__all__ = ["CACHING_BUG_CLASSES"]


CACHING_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="perf.derived_cache_must_match_what_recomputing_would_give",
        invariant=(
            "A cache that serves a *derived* artifact in place of the "
            "expensive input it came from must serve exactly what "
            "recomputing would have produced, and must refuse anything it "
            "cannot prove it understands. The two halves fail differently "
            "and both need their own guard: serving a stale or "
            "wrongly-shaped artifact is silent evidence loss (fewer graph "
            "edges, fewer findings, no error anywhere), while refusing too "
            "eagerly costs only a slow run. The guard is therefore a "
            "result-equality check over several generated inputs PLUS an "
            "observation that the cheap path actually engaged -- an "
            "equality assertion alone passes against an implementation "
            "that ignores the cache and recomputes, which is the behaviour "
            "being removed and which shows up only as memory nobody "
            "measured. Corollary on invalidation: a derived artifact's "
            "validity is its source's validity, so it is named after the "
            "source entry rather than keyed by a second, independently "
            "derived key -- a key that missed one input would serve a "
            "stale artifact, and the inputs are resolved inside the "
            "producer where a copy cannot see them."
        ),
        # The header-graph attach re-parsed an 822 MiB clang AST on every
        # warm run to recompute a 16.5 MiB projection it had already
        # produced identically. The schema is self-describing (the edge
        # dataclasses' own field lists) precisely because a hand-bumped
        # version integer is the kind of registry entry this repository has
        # repeatedly watched go stale.
        fixed_by=(1338, 1339),
        seed_tests=(
            "tests/test_header_graph_projection_cache.py",
            # The same invariant against a *third* producer of the same
            # artifact: a projection streamed from the AST document itself
            # must equal the one built from the whole tree, exactly. Its own
            # module because the thing it can get wrong is different -- not
            # a stale or mis-shaped cache entry, but a walk that loses the
            # state clang's format carries across sibling declarations.
            "tests/test_header_graph_ast_stream.py",
            # A streamed projection has no tree to complete, and the entry
            # it left behind was read as if it had one.
            "tests/test_ast_handoff.py",
        ),
        # `()` deliberately, per this field's own contract: "cli" needs a
        # real Click/`CliRunner` invocation and "python-api" a call through
        # `abicheck.service`, and every seed test here calls
        # `service_header_graph_attach._attach_header_graph` and
        # `dumper._clang_header_dump` directly. Claiming either would
        # conceal exactly the cross-surface gap this registry exists to
        # surface -- recorded below as a known gap instead (CodeRabbit
        # review, PR #1339).
        public_surfaces=(),
        axes={
            "cache_state": ("cold", "warm", "sidecar-discarded"),
            "schema": ("current", "reordered-fields", "unknown-version", "corrupt"),
            # Earns a real entry per this field's frontend rule: a seed test
            # invokes the live `clang -ast-dump=json` backend, not a
            # hand-built AST fragment fed to an internal parser.
            "frontend": ("clang",),
            # How the projection was produced. Every value must yield the
            # identical artifact, and the axis exists because each is a
            # genuinely different mechanism with its own failure: the whole
            # tree (the reference), the streamed document (loses
            # cross-sibling state), the sidecar (stale or mis-shaped).
            "derivation": ("whole-tree", "streamed", "sidecar"),
            # Every filesystem call either entry point makes, against the
            # faults reachable through it -- the axis the first version of
            # this class had no coverage on at all, which is how an
            # unguarded `UnicodeDecodeError` escaped.
            "io_fault": ("invalid-utf8", "eacces", "enospc", "erofs", "eisdir", "eio"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "No seed test for this class reaches a real public "
                    "surface (a Click invocation or a call through "
                    "`abicheck.service`, per `BugClass.public_surfaces`'s "
                    "own contract). The cold/warm equivalence is proven "
                    "through `_attach_header_graph` and the codec through "
                    "its own entry points -- both internal, however real "
                    "the clang backend driving them is. A silent "
                    "recompute or a stale projection would therefore be "
                    "caught at that layer but is not asserted to survive "
                    "into a real `compare`/`dump` invocation's reported "
                    "output. Not attempted here: the measured evidence for "
                    "this change is a CLI run on oneDAL, which is a "
                    "measurement rather than a gating test (CodeRabbit "
                    "review, PR #1339)."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md#phase-4",
            ),
            KnownGap(
                description=(
                    "The equality-plus-mechanism pair is enforced for the "
                    "header-graph projection cache only. The other derived "
                    "caches in this tree (the snapshot cache, the build "
                    "cache, the per-TU source-replay cache) assert their "
                    "own hit/miss behaviour but none of them pairs a "
                    "result-equality check with a count of the expensive "
                    "work actually skipped, so a silent recompute would "
                    "read as a pass there."
                ),
                reference="docs/contribute/measurements/header-graph-attach-memory.md",
            ),
        ),
    ),
    BugClass(
        id="caching.duck_typed_key_attribute_default",
        invariant=(
            "A sharing key built from attributes read off an object by name "
            '(``getattr(parser, "_root", None)``) tells two inputs apart '
            "only while every object carries those attributes. When one "
            "does not, the default makes every such input share one key and "
            "the first input's result is served for all of them -- no "
            "error, just another side's data. So each attribute read by "
            "name is carried by every implementation the reader can be "
            "handed, and a reader whose key would lose its distinguishing "
            "part declines to share instead of keying on the default."
        ),
        # Found on this PR's own branch before merge: the dead-code plan's
        # Stage D deleted `_CastxmlParser._root`, and a live `compare` gave
        # the NEW side the OLD side's SemanticIR. Only the castxml
        # integration lane noticed.
        fixed_by=(1469,),
        seed_tests=(
            "tests/test_header_ast_parser_interface.py",
            # Its `case40_field_layout` header cell (integration) fails on
            # the unfixed code: optimized and reference-mode reports differ.
            "tests/test_family_f5_optimization_reference.py",
        ),
        axes={
            "scope_attributes_exposed": ("none", "each subset", "all"),
            "same_ast": ("yes", "no"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The interface check covers attributes read off a "
                    "variable named `parser`; other duck-typed readers "
                    '(any `getattr(obj, "<literal>", default)` used in a '
                    "key) are not swept."
                ),
                reference="docs/contribute/plans/dead-code-and-single-owner.md",
            ),
        ),
    ),
    BugClass(
        id="cache.computed_output_keyed_without_code_identity",
        invariant=(
            "A cache entry is served only to the code and generated input "
            "that produced it. An entry abicheck computed (a snapshot, "
            "normalized build evidence, a per-TU source-ABI dump, a "
            "header-graph projection) is keyed or stamped by "
            "`storage.code_identity.abicheck_code_fingerprint()`, so any "
            "package edit misses and reverting it hits again. An external "
            "tool's output (the castxml/clang header AST) is keyed by the exact "
            "aggregate header and command line abicheck generates, plus the "
            "source of the modules that shape what is stored: abicheck splices "
            "its own payload into a castxml document and selects or compacts a "
            "clang one, so each backend has its own list "
            "(`CASTXML_AST_OUTPUT_MODULES`, `CLANG_AST_OUTPUT_MODULES`). Every "
            "`DiskCache` in the package is classified as one of these."
        ),
        fixed_by=(1466, 1476),
        seed_tests=(
            "tests/test_code_identity.py",
            "tests/test_header_ast_cache_key_inputs.py",
            "tests/test_family_f5_optimization_reference.py",
        ),
        known_gaps=(
            KnownGap(
                description=(
                    "The trace that keeps `CLANG_AST_OUTPUT_MODULES` complete "
                    "observes the plain clang path and the failing-header "
                    "retry, not the DPC++ multi-document path: `sycl_context` "
                    "is listed from reading the code, since exercising it needs "
                    "a DPC++ driver the test does not provision, so a new "
                    "module on that path would not be caught automatically."
                ),
                reference="tests/test_header_ast_cache_key_inputs.py",
            ),
        ),
    ),
    BugClass(
        id="perf.memo_store_choice_changes_its_counted_history",
        invariant=(
            "A memoized function's hit/miss counters count its calls the same "
            "way whichever store backs it (functools.lru_cache or the "
            "dict-backed memo): a clear drops entries, never the counted "
            "history, and a reset zeroes it. The oracle is a model of the "
            "calls, not either store's own bookkeeping."
        ),
        # Seen as test_signature_normalization's memo check reading hits=-1324
        # on #1989's CI whenever an earlier test in the worker had zeroed stats.
        fixed_by=(1990,),
        seed_tests=("tests/test_memo_stats_across_clear.py",),
        public_surfaces=(),
        axes={
            "store": ("lru_cache", "dict"),
            "clear": ("function", "registry"),
            "sequence": ("every op sequence up to length 4",),
        },
    ),
    BugClass(
        id="cache.hit_identity_follows_the_requested_path",
        invariant=(
            "A content-keyed cache entry is served for every path holding the "
            "same bytes, so a hit must report the identity of the path it was "
            "asked for -- the fields a cold run derives from that path -- and "
            "must equal what an uncached run of the same path would report. "
            "That includes what the dump reads off the path beside the bytes: "
            "a sibling .pyi stub and the SOABI tag in the file name. "
            "The oracle is the uncached run, not the cache's own helper."
        ),
        fixed_by=(1579,),
        seed_tests=(
            "tests/test_snapshot_hit_binary_identity.py",
            "tests/test_family_f5_optimization_reference.py",
        ),
        public_surfaces=("python-api", "cli"),
        axes={
            "rename": ("same-dir-new-basename", "other-dir", "symlink"),
            "sibling": ("stub-added", "stub-edited", "stub-invalid", "stub-removed"),
        },
    ),
    BugClass(
        id="cache.key_identity_must_equal_parse_input_content",
        invariant=(
            "A header-parse cache key changes exactly when the bytes a parse "
            "could read change -- an explicit header, any file under an "
            "include root whatever its suffix, a file passed as an include, "
            "the directories CPATH-style variables add -- or when an input's "
            "path spelling changes, and never for a metadata-only touch "
            "(ADR-062 D11). The compiler's system directories enter by "
            "spelling; a cached entry is served only while every system "
            "header its parse read (the depfile manifest) is unchanged and "
            "no file shadowing one has appeared, and a miss equals an "
            "uncached parse. Every key (whole-snapshot, clang AST, castxml "
            "AST) is checked against an oracle built from the inputs with "
            "os.walk, and the manifest against the fixture's own include "
            "structure and an uncached parse, not against the key code."
        ),
        # The suffix filter dates from #454; mtime-in-identity and the
        # unhashed system directories were recorded known gaps.
        fixed_by=(454,),
        seed_tests=(
            "tests/test_cache_identity_mutations.py",
            "tests/test_cache_walk_excludes_own_cache.py",
            "tests/test_cache_dep_manifest.py",
            "tests/test_cache_dep_manifest_clang.py",
            # its header_disk_cache_warm_after_touch cell (integration)
            "tests/test_family_f5_optimization_reference.py",
        ),
        axes={
            "mutation": (
                "content",
                "mtime-only",
                "identical-rewrite",
                "non-header-suffix",
                "suffix-less",
                "file-include",
                "system-dir",
                "system-dir-not-read",
                "system-dir-shadow",
                "system-dir-deleted",
                "env-include",
                "path-move",
                "vcs-metadata",
            ),
            "key": ("whole-snapshot", "clang-ast", "castxml-ast"),
        },
    ),
    BugClass(
        id="cache.roundtrip_must_preserve_what_downstream_scoping_reads",
        invariant=(
            "A cache that serves a snapshot in place of an extraction "
            "preserves every piece of state a downstream step reads, "
            "including runtime-only carriers the public codec drops on "
            "purpose: scope(store-then-reload(s)) == scope(s) for every "
            "fresh snapshot s, and an entry that cannot restore that state "
            "is a miss, never an unattributed hit."
        ),
        # #1726 worked around the asymmetry (finished tier re-extracts);
        # the declaring-header sidecar fixes its cause.
        fixed_by=(1726,),
        seed_tests=(
            "tests/test_dump_cache_rescope_roundtrip.py",
            "tests/test_family_f5_optimization_reference.py",
        ),
        axes={
            "attribution": ("mixed", "only-system", "unknown-origin", "multi"),
            "sidecar": ("present", "missing"),
            "source": ("generated", "gcc-fixture", "libssl"),
        },
    ),
    BugClass(
        id="cache.canonical_form_check_uses_a_different_order_than_the_producer",
        invariant=(
            "When a stage skips expensive work for input already in a "
            "canonical form, every producer of that input must emit the "
            "same canonical form: one sort key, not two that agree on most "
            "inputs. Two keys that differ only on a corner (here "
            "`pathlib.Path` component order versus whole-string order, "
            "which disagree exactly where `foo.h` sits beside `foo/`) make "
            "the skip silently never fire on that corner, and the cost "
            "doubles without any wrong answer to notice. The test must "
            "generate the corner (sibling file/directory pairs, names "
            "around `.`/`-`/`_`, which all sort before `/`) and assert the "
            "producer's output is already canonical by the consumer's own "
            "definition, plus one end-to-end count of the expensive work."
        ),
        # SVS field run 2026-11-03: a `-H <dir>` compare under the clang
        # frontend parsed each side twice (4 clang cache entries, 2.2x CPU,
        # 1.9x RSS) because `header_utils.iter_directory_headers` sorted by
        # `Path` while ADR-082's `header_order_witness.canonical_header_order`
        # sorts by `str(resolve())`; the witness then re-ran `dumper.dump`.
        fixed_by=(1920,),
        seed_tests=("tests/test_header_dir_expansion_canonical_order.py",),
        public_surfaces=("cli:compare",),
        axes={
            "tree_shape": ("file beside same-stem dir", "nested pairs", "no pair"),
            "name_chars": (".", "-", "_", "alnum"),
        },
    ),
    BugClass(
        id="perf.proof_computed_on_every_input_but_read_on_few",
        invariant=(
            "A costly derived fact that only some comparisons read is computed "
            "when one of them reads it, not on every input: the producer must "
            "be able to defer it, the consumer must decide from what the "
            "inputs recorded whether it needs it, and a deferred result must "
            "never be served where the fact is expected (its cache key differs). "
            "The test asserts both directions: no extra work when the fact is "
            "not read, and the fact present when it is."
        ),
        # The ADR-082 order witness re-parsed every side whose declared
        # header list was unsorted, although the proof is only read when the
        # two sides' header_sequence values differ (~11% of a 30-header
        # compare declaring part0.h..part29.h on both sides).
        fixed_by=(1928,),
        seed_tests=(
            "tests/test_header_order_witness_deferred.py",
            "tests/test_header_dir_expansion_canonical_order.py",
        ),
        public_surfaces=("cli:compare",),
        axes={
            "sequences": ("equal", "permuted", "inserted", "no headers"),
            "proof": ("neither side", "one side", "both sides"),
        },
    ),
)
