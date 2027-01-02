"""Regression contracts for repeated content-derived work."""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

DERIVED_WORK_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="perf.pure_content_digest_recomputed_per_consumer",
        invariant=(
            "A pure, expensive, content-derived value reached by several "
            "independent consumers within one run must be computed at "
            "most once per distinct input, not once per consumer. The "
            "guard is a count of the expensive work actually performed "
            "during a real run, bounded by the number of distinct inputs "
            "— never an assertion that one named consumer uses the cache, "
            "which forecloses exactly that call site and says nothing "
            "about the next one added."
        ),
        # v19 oneAPI scan: every graph-shaped compare regressed ~1.7-1.8x
        # against v18 (oneTBB pair 431s -> 740s, self-compare 406s -> 726s).
        # cProfile put 404s of a 620s run inside
        # `serialization.snapshot_content_digest` at n=6 over two snapshots;
        # v18 was n=2. A fourth `same_persisted_content` caller had been
        # added without anyone noticing the third, and nothing anywhere
        # measured the count.
        fixed_by=(1245,),
        seed_tests=(
            "tests/test_surface_metrics_fan_in_index.py",
            "tests/test_snapshot_digest_recomputation.py",
            "tests/test_edit_corpus_coverage.py",
            # Two readers of one clang document, and two probers of one header set.
            "tests/unit/extract/test_shared_clang_tree.py",
            "tests/unit/extract/test_early_layouts.py",
            # A failed parse of every header, to learn what one line says.
            "tests/unit/extract/test_refusing_headers.py",
            # One walk of a clang tree, whatever the number of its readers.
            "tests/unit/extract/test_clang_tree_index.py",
            # One graph finalized per pass, and one pair's edge diff per consumer.
            "tests/unit/model/test_derived_graph_id.py",
            "tests/test_source_graph_role_diff.py",
            # The same class in the clang header backend: three pure,
            # AST-derived template-parameter indexes rebuilt once per
            # constructed parser rather than once per distinct AST, so a
            # six-member shared-header fan-out ran each builder 14 times for
            # 2 distinct answers. Same guard shape, per this class's own
            # invariant -- a count of the builds a real run performs, bounded
            # by the number of distinct inputs, not an assertion that one
            # named call site consults the cache.
            "tests/test_clang_template_index_reuse.py",
            "tests/test_clang_template_index_reuse_e2e.py",
            "tests/test_export_existence_reconciliation.py",
            # Found by profiling the 100 most downloaded conda-forge native
            # libraries: name tables, macro environments, demangled names and
            # node equality recomputed per finding, function or node pair.
            "tests/unit/compare/test_comparison_shared_work.py",
            "tests/unit/compare/test_compare_stage_shared_work.py",
            "tests/unit/buildsource/test_graph_reconcile_cost.py",
            "tests/unit/extract/test_dwarf_die_decoder.py",
            "tests/unit/model/test_call_binding.py",
            "tests/unit/model/test_edge_subset.py",
            "tests/test_inline_variable_cpp_detection.py",
            "tests/unit/extract/test_castxml_private_class_reach.py",
        ),
        public_surfaces=("cli", "python-api"),
        axes={
            "front_end": ("cli", "typed_api"),
            "pairing": ("content-identical", "genuinely-different"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The bound is enforced for the pairwise `compare` "
                    "paths that open a digest scope. Other snapshot-digest "
                    "consumers outside one — `workflows/"
                    "bundle_stored_pair_compare.py`'s stored-pair route — "
                    "are correct but unmemoized, and no gate fails if a "
                    "future front end forgets to open a scope."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
        ),
    ),
)
