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

"""Classifies a PR's changed files for ``.github/workflows/performance.yml``.

The Performance workflow's PR-triggered jobs (``scaling``, ``regression``,
``l2-cli-perf``, which also runs the header-graph gate) only need to run when a PR
actually touches performance-sensitive code -- previously this was a
``pull_request.paths:`` YAML filter on the whole workflow trigger. That has a
real structural cost this module exists to remove: a *trigger-level* path
filter means the workflow itself never registers a check run on a
non-matching PR, and the pattern list lived only in unversioned, untestable
YAML glob strings, hand-maintained by inspection. Both were real, not
theoretical -- two genuinely perf-sensitive changes (Bazel/CMake aquery/
cquery scoping, auto-applied L3 compiler context onto every L2 header parse)
merged with **no** Performance check run at all because the list hadn't been
updated to cover them (see docs/contribute/performance.md "Coverage gaps this
workflow does not close").

The fix is the standard "classifier job" pattern: the workflow trigger itself
drops its ``paths:`` filter (so the workflow -- and its check run -- always
fires on every qualifying PR event), and a cheap first job diffs the PR's
changed files against :data:`PERF_SENSITIVE_PATTERNS` (this module, not YAML)
to decide whether the expensive downstream jobs actually run. The pattern
list moving to a real Python module means it can be unit-tested (see
``tests/test_classify_perf_paths.py``) instead of only exercised by whichever
PR happens to touch a listed path.

The jobs then take turns: see :data:`MEASUREMENTS`.

Deliberately ONE shared pattern list gating every downstream job
uniformly, not a per-job shard split (despite this file's "choose shards"
framing in earlier design discussion) -- ``check_header_graph_perf.py``
imports ``abicheck.buildsource.header_graph`` (reached through
``service._attach_header_graph``), so even a directory as specifically-named
as ``abicheck/buildsource/`` is relevant to the header-graph jobs, not just
the compare()-scaling jobs the directory's own name suggests. A precise
per-job split needs a verified transitive-import trace from each of
``benchmark_scaling.py``'s and ``check_header_graph_perf.py``'s own entry
points, which is real, separate work -- a *wrong* split would silently
under-cover one shard, exactly the failure mode this module exists to close,
so it is not attempted speculatively here. Tracked as a known follow-up in
docs/contribute/performance.md rather than guessed at.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import sys
from collections.abc import Iterable
from pathlib import Path

#: fnmatch-style path patterns (Python's ``fnmatch`` does not treat ``/`` as
#: special, so a single ``*`` -- and therefore ``**`` -- already matches
#: across path separators; no separate "double star" handling is needed).
#: This is the exact file set ``performance.yml``'s ``pull_request.paths:``
#: filter previously enumerated directly in YAML -- ported verbatim, not
#: reconsidered, so introducing the classify job changes *where* this list
#: lives, not what it covers.
PERF_SENSITIVE_PATTERNS: tuple[str, ...] = (
    # Detector core: the compare() pipeline benchmark_scaling.py exercises.
    "abicheck/diff_*.py",
    "abicheck/checker.py",
    "abicheck/checker_policy.py",
    # ADR-061 gap B moved checker_policy.py's real verdict-classification
    # logic (compute_verdict/effective_category, called once per detected
    # change -- checker.compare()'s own hot path per the benchmark_scaling.py
    # union_churn/internal_leak scenarios) to policy/classification.py;
    # checker_policy.py itself is now a re-export facade. Both stay listed:
    # the facade for any caller still routing through it, the real owner so
    # a PR touching only the moved logic isn't invisible to this classifier.
    "abicheck/policy/classification.py",
    # checker_policy.py's evidence-status half (EvidenceTier.rank,
    # is_cross_source_resolved, has_binary_evidence) moved to
    # model/evidence_status.py alongside classification.py -- checker.py's
    # own compare() and policy/severity.py's gate path both call
    # is_cross_source_resolved() per finding, so this module is exactly as
    # perf-sensitive as its classification.py sibling (Codex review, fresh
    # evidence).
    "abicheck/model/evidence_status.py",
    # checker.compare() calls the registry's ensure_loaded()/run_all() for
    # every comparison this workflow benchmarks -- detector discovery,
    # ordering, and dispatch are exactly as load-bearing as checker.py
    # itself (abicheck/CLAUDE.md's own "Classify changes" pipeline stage
    # lists these two alongside checker.py/checker_policy.py), and were
    # missing from both this list and the paths: filter it replaced (Codex
    # review, fresh evidence -- a pre-existing gap this classify job's own
    # PERF_SENSITIVE_PATTERNS ported forward rather than introduced).
    "abicheck/detectors.py",
    "abicheck/detector_registry.py",
    "abicheck/post_processing.py",
    "abicheck/compare/internal_leak.py",
    "abicheck/compare/internal_leak_graph.py",
    "abicheck/compare/internal_leak_names.py",
    "abicheck/compare/internal_leak_paths.py",
    "abicheck/demangle.py",
    "abicheck/binary_fingerprint.py",
    "abicheck/diff_namespaces.py",
    "abicheck/versioned_symbol_scheme.py",
    "abicheck/surface.py",
    "abicheck/policy/suppression/rules.py",
    "abicheck/report/html_compute.py",
    "abicheck/sarif.py",
    "abicheck/junit_report.py",
    "abicheck/policy/severity.py",
    "abicheck/serialization.py",
    "abicheck/storage/snapshot_codec.py",
    "abicheck/storage/snapshot_schema_versions.py",
    "abicheck/storage/snapshot_encode.py",
    "abicheck/storage/snapshot_decode_declarations.py",
    "abicheck/storage/snapshot_reliability_flags.py",
    # Every flat binary/debug parser `dumper.py` calls, not just the two that
    # happened to be listed: `parse_elf_metadata` is the first thing an ELF dump
    # does and `dwarf_*` is what an L1 fallback reads, so an ELF/DWARF parsing
    # regression skipped every perf job -- including the full-CLI L2 gate, whose
    # fixture is an ELF workload (Codex review). Derived set, checked by
    # `test_every_parser_dumper_imports_is_covered`.
    "abicheck/elf_metadata.py",
    "abicheck/pe_metadata.py",
    "abicheck/macho_metadata.py",
    "abicheck/dwarf_metadata.py",
    "abicheck/dwarf_advanced.py",
    "abicheck/dwarf_unified.py",
    "abicheck/dwarf_snapshot.py",
    "abicheck/dwarf_utils.py",
    # Binary file helpers `dumper.py` reaches for on every artifact it opens;
    # surfaced by the derived test rather than by inspection.
    "abicheck/binary_utils.py",
    "abicheck/dumper.py",
    "abicheck/dwarf_presence.py",
    # The whole `service*.py` family by glob, not the facade alone. Naming only
    # `service.py` covered the re-export and missed the owner: `_attach_header_graph`
    # lives in `service_header_graph_attach.py`, which `service.py` merely
    # re-exports for import stability -- so the in-process header-graph benchmark
    # and every full-CLI live dump execute code a PR could change while skipping
    # every performance job (Codex review). The same argument applies to the rest
    # of the family (dump/compare pipelines, native dump, render, metadata and
    # header-scoped attach): each is real work inside a measured window, and a
    # per-file list is exactly what went stale here, so this follows the
    # `buildsource/**` precedent and sweeps the family.
    "abicheck/service*.py",
    # The typed compare pipeline (resolve + execute), moved out of the root
    # `service*.py` family by ADR-061. Same measured window as the glob above.
    "abicheck/workflows/compare/**",
    "scripts/benchmark_scaling.py",
    # The harnesses themselves, by prefix rather than by name: the full-CLI
    # harness has already been split twice under the file-size cap
    # (`l2_cli_validation.py`, `l2_cli_gating.py`), and a split that moves the
    # validation or gating logic out of a classified file and into an
    # unclassified one silently stops a PR weakening it from being measured.
    "scripts/l2_cli_*.py",
    "scripts/check_l2_cli_perf.py",
    "scripts/check_header_graph_perf.py",
    "scripts/perf_measurement.py",
    "scripts/perf_baseline.py",
    "scripts/perf_receipt.py",
    "tests/test_performance.py",
    "tests/test_perf_dump_scaling.py",
    "tests/test_benchmark_scaling.py",
    # Every buildsource module (header/include/call/type graph, L3 build
    # evidence collection, Bazel/CMake/Ninja/Make adapters, S1-S6 source
    # replay, the preprocessor pre-scan, ...) -- a directory glob rather than
    # an enumerated file list, since this tree gained real, previously-
    # unguarded perf-sensitive changes a per-file list missed entirely (P0.2
    # Bazel aquery/cquery scoping, P0.3 auto-applying L3 compiler context to
    # every L2 header parse -- both merged with no Performance check run at
    # all). Also reached by check_header_graph_perf.py (buildsource.
    # header_graph, via service._attach_header_graph) -- not core-only.
    "abicheck/buildsource/**",
    "abicheck/extract/declaration_provenance.py",
    "abicheck/storage/header_ast_cache.py",
    "abicheck/extract/headers/ast_config.py",
    "abicheck/extract/headers/sysinc.py",
    "abicheck/dumper_clang.py",
    "abicheck/dumper_clang_errors.py",
    "abicheck/extract/headers/toolchain.py",
    "abicheck/extract/headers/castxml/dumper.py",
    "abicheck/compile_context.py",
    "abicheck/extract/headers/castxml/policy.py",
    "abicheck/header_utils.py",
    "action/install-castxml.sh",
    "scripts/check_header_graph_perf.py",
    "tests/test_header_graph_perf_gate.py",
    # scan()/dump()/compare() orchestration, resolution, and caching -- the
    # owners of scan latency a narrower path filter previously missed
    # entirely (no scan-shaped scenario ran under this workflow at all for a
    # change to any of these).
    "abicheck/dry_run_estimate.py",
    "abicheck/workflows/dump/cache/api.py",
    "abicheck/workflows/dump/cache/key.py",
    "abicheck/workflows/dump/cache/store.py",
    "abicheck/cli_buildsource.py",
    "abicheck/cli_buildsource_helpers.py",
    "abicheck/cli_dump_helpers.py",
    "abicheck/cli_resolve.py",
    # The eval-suite scan-level scalability harness, and the shared
    # measurement/threshold/classification modules the perf-gate scripts (and
    # this workflow's own classify job) import.
    "skills-src/evaluation/field/scan_level_scaling.py",
    "skills-src/evaluation/field/scaling.py",
    "scripts/perf_measurement.py",
    "scripts/perf_baseline.py",
    "scripts/classify_perf_paths.py",
    "tests/test_classify_perf_paths.py",
    ".github/workflows/performance.yml",
    # The full-CLI L2 harness (scripts/check_l2_cli_perf.py) and its own
    # measurement layer. Listed because a change to any of them changes what the
    # perf lane measures, and an unmeasured harness change is how a lane comes
    # to report a pass it never earned.
    "scripts/check_l2_cli_perf.py",
    "scripts/l2_cli_fixture.py",
    # The growth-rate sibling (headers x libraries sweep through the real CLI),
    # and the multi-library release path it is the only gate for: the
    # directory compare's per-member signature walk and release-level
    # reconciliation, which is where its measured super-linear term lives
    # (docs/contribute/known-gaps.md, "Multi-library L2 compare scales
    # quadratically with library count").
    "scripts/check_l2_scaling_perf.py",
    "tests/test_l2_scaling_perf_gate.py",
    "abicheck/qualified_name_segments_walk.py",
    "abicheck/policy/release_*.py",
    "abicheck/compare/bundle_*.py",
    "scripts/perf_receipt.py",
    "scripts/l2_real_profiles.py",
    "tests/test_l2_cli_perf_gate.py",
    "tests/test_perf_receipt.py",
    "tests/test_l2_real_profiles.py",
    # The full-CLI L2 harness exercises the real `dump` and `compare` commands
    # end to end, so the CLI entry points, their option/config resolution, the
    # orchestration the commands route through, the report renderers the run
    # writes with, and the storage codec the stored-operand scenarios load
    # through are all inside the window it measures. Previously none of these
    # were listed: the pattern list predates a full-CLI level existing, and was
    # written for two in-process harnesses that never start an interpreter or
    # render a report.
    #
    # Listed per real dependency rather than by directory name (AGENTS.md: "не
    # разделяй jobs по названиям каталогов без проверки реальных зависимостей"),
    # and verified against what the harness's own scenarios actually invoke --
    # `abicheck dump`, `abicheck compare` (live/live, stored/live,
    # stored/stored, --no-baseline, --dry-run, json and markdown renderers).
    "abicheck/cli.py",
    "abicheck/frontends/cli/**",
    "abicheck/cli_compare*.py",
    "abicheck/cli_dump*.py",
    "abicheck/cli_options.py",
    "abicheck/report/**",
    "abicheck/workflows/**",
    "abicheck/storage/**",
    "abicheck/comparability.py",
    "abicheck/snapshot_io.py",
    # The L2 *extraction* layer. Omitting it was a real hole in the extension
    # above, which covered the frontend, renderer, orchestration and storage
    # paths but not the stage that actually produces L2 evidence: a PR touching
    # only `extract/semantic_normalizer.py` or `dumper_manifest.py` classified as
    # not-perf-sensitive, so none of the perf jobs -- including the full-CLI L2
    # gate, whose whole subject is this path -- would have measured it.
    #
    # Verified against the real import graph rather than assumed from the
    # directory name: `dumper.py` imports `extract.export_symbol_identity`,
    # `extract.header_ast_backend` and `extract.header_ast_fields` at module
    # scope, and resolves `dumper_manifest.resolve_header_ast_result` and
    # `workflows.dump.hybrid.run_hybrid_dump` lazily on the dump path.
    "abicheck/extract/**",
    # Every `dumper_*` sibling `dumper.py` actually imports. Six of these were
    # missing and were found by deriving the set from `dumper.py`'s own imports in
    # `tests/test_classify_perf_paths.py` rather than listing them by hand --
    # which is the same omission, one layer down, that the extract/ hole was.
    # That test now fails if `dumper.py` starts importing a sibling no pattern
    # here covers.
    "abicheck/extract/headers/manifest.py",
    "abicheck/extract/headers/castxml/probe.py",
    "abicheck/dumper_contract.py",
    "abicheck/extract/debug_dump.py",
    "abicheck/workflows/dump/elf_fallback.py",
    "abicheck/extract/elf_symbol_classify.py",
    "abicheck/extract/dwarf_layout_backfill.py",
    # The module entry point. Every measured command is launched as
    # `python -m abicheck`, which executes BOTH of these before reaching cli.py --
    # so the full-CLI lane, whose largest single cost is interpreter startup and
    # import, was skipped for a change to the exact startup path it measures.
    "abicheck/__main__.py",
    "abicheck/__init__.py",
    # ADR-061's innermost ring. Every object the measured L2 pipeline passes
    # between stages is defined here: extraction constructs them, storage
    # encodes and decodes them, comparison walks them, reporting projects them.
    # So a change to one of their layouts or to a shared normalization
    # primitive (`signature_normalization`, `semantic_ir`, `snapshot`) can
    # regress the whole full-CLI workload without touching a single file the
    # list above names -- and every perf job was skipped for it (Codex review).
    # Whole-subtree, not a file list: the dependency is on the ring, not on the
    # particular modules today's pipeline happens to touch, and a file list
    # here would go stale exactly the way the pre-`extract/**` one did.
    "abicheck/model/**",
)


#: The PR-vs-base measurements, with the files that are each one's own harness.
#: A pull request takes one in turn by its number, and those whose harness it
#: changes. The daily run of the workflow takes all of them over ``main``.
MEASUREMENTS: dict[str, tuple[str, ...]] = {
    "regression": ("scripts/benchmark_scaling.py",),
    "l2-cli": (
        "scripts/check_l2_cli_perf.py",
        "scripts/check_l2_scaling_perf.py",
        "scripts/l2_cli_*.py",
    ),
    "header-graph": ("scripts/check_header_graph_perf.py",),
}

#: A change to one of these can alter every measurement.
SHARED_HARNESS: tuple[str, ...] = (
    ".github/workflows/performance.yml",
    "action/install-castxml.sh",
    "scripts/classify_perf_paths.py",
    "scripts/perf_*.py",
)


def _matches(files: list[str], patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatch(f, pattern) for f in files for pattern in patterns)


def measurements(changed_files: Iterable[str], number: int) -> list[str]:
    """The measurements that perf-sensitive pull request *number* takes."""
    files = list(changed_files)
    if _matches(files, SHARED_HARNESS):
        return list(MEASUREMENTS)
    turn = list(MEASUREMENTS)[number % len(MEASUREMENTS)]
    return [
        name
        for name, own in MEASUREMENTS.items()
        if name == turn or _matches(files, own)
    ]


def changed_files_are_perf_sensitive(changed_files: Iterable[str]) -> bool:
    """True if any *changed_files* path matches `PERF_SENSITIVE_PATTERNS`."""
    files = list(changed_files)
    return any(
        fnmatch.fnmatch(f, pattern)
        for f in files
        for pattern in PERF_SENSITIVE_PATTERNS
    )


def matched_patterns(changed_files: Iterable[str]) -> dict[str, str]:
    """Map each matching changed file to the pattern it matched (first hit).

    Purely for the classify job's own diagnostic log line -- lets a PR author
    see *why* the lane ran (or, absent from this mapping, why it didn't)
    without having to read :data:`PERF_SENSITIVE_PATTERNS` by hand.
    """
    hits: dict[str, str] = {}
    for f in changed_files:
        for pattern in PERF_SENSITIVE_PATTERNS:
            if fnmatch.fnmatch(f, pattern):
                hits[f] = pattern
                break
    return hits


def _write_github_output(name: str, value: str) -> None:
    gh_output = os.environ.get("GITHUB_OUTPUT")
    line = f"{name}={value}\n"
    if gh_output:
        with open(gh_output, "a", encoding="utf-8") as f:
            f.write(line)
    else:
        # Local/manual invocation (no GITHUB_OUTPUT env var set) -- print the
        # same "key=value" shape to stdout so this is still --help-usable and
        # scriptable outside Actions.
        print(line, end="")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--files-from",
        type=Path,
        default=None,
        help="File of changed paths, one per line (default: read stdin)",
    )
    parser.add_argument(
        "--always",
        action="store_true",
        help=(
            "Skip classification and unconditionally report run=true. For "
            "triggers with no base revision to diff against (schedule, "
            "workflow_dispatch) -- pull_request.paths: never applied to "
            "those triggers either, so this preserves that pre-existing "
            "behaviour rather than changing it."
        ),
    )
    parser.add_argument(
        "--force-label",
        default=None,
        help=(
            "The label name that force-runs the lane regardless of changed "
            "paths. If this name is present in --current-labels, run=true "
            "unconditionally -- this is the actual fix for a pre-existing "
            "gap: the workflow's own comment claimed adding a 'performance' "
            "label re-triggers the lane, but no condition ever checked the "
            "label name, so a 'performance' label on a PR touching no "
            "listed path silently did not force a run."
        ),
    )
    parser.add_argument(
        "--current-labels",
        default=None,
        help=(
            "Comma-separated label names currently attached to the PR (e.g. "
            "github.event.pull_request.labels.*.name, joined). Deliberately "
            "the PR's *current* label set, not github.event.label.name -- "
            "the latter is populated only on the one labeled/unlabeled event "
            "that added/removed a label and is empty on every other "
            "pull_request sub-event (opened/reopened/synchronize), so a "
            "later push to an already-'performance'-labeled PR would "
            "silently stop force-running once the triggering event was no "
            "longer the labeling itself (Codex review)."
        ),
    )
    parser.add_argument(
        "--pr-number",
        type=int,
        default=None,
        help=(
            "Take the PR-vs-base measurements in turn by this number. Without "
            "it, and with a force label or `ci:full`, every one of them runs."
        ),
    )
    args = parser.parse_args(argv)

    current_labels = {
        label.strip()
        for label in (args.current_labels or "").split(",")
        if label.strip()
    }
    if args.force_label is not None and args.force_label in current_labels:
        run = True
        changed: list[str] = []
    elif args.always:
        run = True
        changed = []
    else:
        text = args.files_from.read_text() if args.files_from else sys.stdin.read()
        changed = [line.strip() for line in text.splitlines() if line.strip()]
        run = changed_files_are_perf_sensitive(changed)

    forced = args.force_label in current_labels or "ci:full" in current_labels
    if not run:
        measure = []
    elif args.pr_number is None or forced:
        measure = list(MEASUREMENTS)
    else:
        measure = measurements(changed, args.pr_number)

    _write_github_output("run", "true" if run else "false")
    _write_github_output("measure", " ".join(measure))

    print(
        f"perf-sensitive: {run} ({len(changed)} changed file(s) checked)",
        file=sys.stderr,
    )
    if changed:
        hits = matched_patterns(changed)
        if hits:
            print("matched:", file=sys.stderr)
            for f, pattern in sorted(hits.items()):
                print(f"  {f}  (pattern: {pattern})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
