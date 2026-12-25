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

"""Bug classes about how a finding reaches a *report*.

A themed sibling of :mod:`manifest`, following the same split
``manifest_tool_surface`` established: these are defects in the projection
layer -- a value that restructures the document rendering it, an audit field
resolved one way by one entry-builder and another way by its sibling -- not
in detection or in the CLI surface. Keeping them here is also what lets the
registry keep growing one entry per closed class without ``manifest.py``
outrunning its recorded size baseline.

Query the registry through ``manifest.get``/``manifest.BUG_CLASSES``;
nothing should import this module directly.
"""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

__all__ = ["REPORT_BUG_CLASSES"]

REPORT_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="report.untrusted_value_escapes_its_cell",
        invariant=(
            "A value the report does not control — a detector's description, "
            "a demangled symbol, an extractor's error text, a file path — is "
            "data, never structure. Rendering it into a structured format "
            "(a Markdown table cell or code span today) must not let any "
            "character in it end a row, split the table, or close a span. "
            "The escaping rule has exactly one owner per format, shared by "
            "every renderer, and its contract is stated over generated "
            "adversarial values: a row assembled from n escaped cells always "
            "parses back to n cells, for any n and any values. The oracle "
            "counts separators off the rendered text and never re-runs the "
            "escaper, so a bug in the escaper cannot make the check agree "
            "with it."
        ),
        # #1185-era: `report/no_baseline.py`'s finding tables interpolated
        # `change.description`/`change.symbol` raw, and the only escaping
        # helper in the package was private to `report/comparison_scope.py`.
        # Sharing it exposed a hole that helper had shipped with for its
        # whole life: an odd-length run of backslashes immediately before a
        # pipe pairs off against the escape emitted for that pipe, leaving a
        # live cell separator. The generated-input property tests falsified
        # both the original rule and the first, too-narrow fix for it.
        fixed_by=(1185,),
        seed_tests=(
            "tests/test_markdown_cell.py",
            "tests/test_no_baseline_report_formats.py",
            # The renderer-parity matrix reads every Markdown and review
            # rendering back as a CommonMark reader sees it (prose, code
            # spans, table cells, demangled names).
            "tests/unit/report/test_renderer_parity_matrix.py",
            # The PR comment, read back the same way.
            "tests/test_report_reads_as_written.py",
        ),
        # `()` and not `("cli",)`: both seed tests call the renderers and the
        # escaper directly, never through Click or `abicheck.service`. A
        # claimed surface a seed test does not reach conceals exactly the
        # missing cross-surface coverage this registry exists to surface
        # (CodeRabbit review; the same rule Codex established in PR #885).
        public_surfaces=(),
        axes={
            "hostile_character": (
                "pipe",
                "backslash",
                "backtick",
                "newline",
                "control",
                "angle-bracket",
            ),
            # Only what a seed test really renders. The scope table shares
            # the escaper but no seed test drives a hostile value through
            # it, so listing it here would overstate coverage -- recorded as
            # a known gap below instead (CodeRabbit review).
            "renderer": ("audit-findings-table", "markdown", "review", "pr-comment"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Only the Markdown renderers route through the shared "
                    "escaper. The HTML, SARIF, JUnit and text renderers each "
                    "carry their own quoting (or rely on a serializer's), and "
                    "no gate asserts that a renderer interpolating an "
                    "untrusted value uses an escaper at all — a new renderer "
                    "can still interpolate one raw."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
            KnownGap(
                description=(
                    "`report/comparison_scope.py`'s scope tables route "
                    "through the same shared escaper, but no seed test "
                    "renders a hostile value through that table -- the "
                    "escaper's own contract is covered, the scope table's "
                    "use of it is covered only by construction."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
        ),
    ),
    BugClass(
        id="report.finding_entry_builder_parity",
        invariant=(
            "Every per-finding entry-builder for a shared `Change` "
            "(`compare`'s `changes[]`, `scan --against`'s baseline dicts, "
            "the release fan-out's capped `findings`, `compare "
            "--no-baseline`'s audit rows) must resolve an audit field (e.g. "
            "`reclassified_by`, a suppression's rule provenance) via one "
            "canonical helper -- never a sibling silently omitting a field "
            "another computes. The same rule holds *between formats* of one "
            "report: a fact one projection publishes and its siblings drop "
            "leaves a consumer of the quiet format unable to act on the run "
            "it was handed. And *between routes* of one comparison: a report "
            "field the native CLI computes must be computed by the shared "
            "pipeline every route (typed API, release member) runs, never by "
            "a front end alone."
        ),
        # #1185-era follow-up, two instances of the same shape. The audit's
        # suppressed rows read `Change.suppression_rule` -- the `label or
        # reason` display collapse -- while `reporter.py`'s sibling already
        # resolved the full ADR-067 record through
        # `DispositionLedger.rule_for`, so a waiver stating both lost its
        # reason and source file. And the JUnit projection published only
        # the total exit code where JSON/Markdown/oneline/SARIF all named
        # the orthogonal axis that fired.
        fixed_by=(1176, 1185, 1304, 1773),
        seed_tests=(
            # ADR-072: the PR comment was a third instance of this exact
            # shape, and the largest -- `confidence`, `evidence_tier(s)`,
            # `coverage_warnings` and every per-finding *one-sided*
            # `old_value`/`new_value` were published by the JSON projection
            # and dropped by the comment adapter at every detail level,
            # `full` included. The seed test states the class as an
            # invariant over the whole old/new x present/absent/zero/false/
            # empty-string product plus a JSON-vs-comment agreement check,
            # rather than one assertion per dropped field.
            "tests/test_pr_comment_reporting.py",
            "tests/test_disposition_reclassification.py",
            # The audit's own suppression-provenance suite moved here when
            # `test_no_baseline_report_formats.py` crossed its module-size
            # cap. That module still carries the exit-axis half of this
            # class; naming only it left the `suppression-provenance` record
            # and renderer axes declared below unbacked by any seed test
            # (Codex review, P2).
            "tests/test_no_baseline_suppression_provenance.py",
            "tests/test_no_baseline_report_formats.py",
            # F2 route parity (PR #TBD, fix/family-findings-b):
            # `old_evidence_depth`/`new_evidence_depth` and `suppression_audit`
            # were set only by the native CLI, and the typed API/release member
            # reported a different `effective_config_digest` tier for the same
            # configuration. The harness diffs whole reports across routes over
            # an operand corpus x config axes, with an empty KNOWN_DIVERGENCES.
            "tests/test_family_f2_route_parity.py",
            # Between formats, for a *derived* fact: HTML bucketed findings
            # by two hand-kept kind subsets and Markdown counted removals by
            # a `*_removed` name suffix, while JSON and the PR comment read
            # the registry-declared operation/entity. The seed test renders
            # one policy-bearing fixture in every format against a
            # hand-written oracle table.
            "tests/test_report_format_bucket_parity.py",
            # Between formats, for a derived *count*: the review groups
            # counted "gating" from a member's raw verdict, so Markdown and
            # the digest stated "6 gating finding(s)" over six JSON
            # `gate_contribution: 0` members (SVS field report), and "2 gating"
            # under `Gate: PASS` for a severity config demoting ABI breaks.
            # Both now read `policy.gate_contribution`; the oracle renders a
            # corpus x gate scheme x contract state and compares every stated
            # count with the JSON's per-finding field and the ledger.
            "tests/unit/report/test_report_gating_consistency.py",
            "tests/test_report_gating_consistency_examples.py",
            # Every dispatch format (`_PROJECTIONS` plus `oneline`) rendered
            # from one finding set over four scenarios (mixed breaking,
            # compatible, suppressed, scope-excluded and acknowledged names
            # with Markdown-special characters; a 300-row overflow; a fully
            # suppressed run; a clean run), checked against the JSON oracle:
            # stated verdict and counts, itemised gating lists, and the
            # omission count of every truncated list. Formats come from the
            # dispatch table, so a new one fails until it has an extractor.
            "tests/unit/report/test_renderer_parity_matrix.py",
            # An acknowledged break that `breaks: accept` removes from the gate,
            # under a severity config that demotes an ABI break: the severity
            # block, the ledger, the review groups and every format's gating
            # line must state the count the process exit was decided by.
            "tests/unit/report/test_accepted_break_gating_surfaces.py",
            # The same setting across a release's members: the legacy release
            # exit read each member's verdict, which still counts the break.
            "tests/test_acknowledgment_release_and_api.py",
            # Two-sided SARIF's suppression justification against the JSON
            # report's rule record, for every disposition source.
            "tests/test_sarif_suppression_disposition_sources.py",
        ),
        axes={
            # Only what a seed test really drives -- and *all* of it. This
            # tuple omitted `sarif` while
            # `test_every_format_carries_the_reason_and_source_not_just_the_label`
            # parametrizes over `NO_BASELINE_SUPPORTED_FORMATS` minus
            # `oneline`, which includes it. Understating coverage sends a
            # contributor to write a test that already exists, the mirror of
            # the overstating case the known gap below describes (Codex
            # review, P2). The renderer-parity matrix drives every dispatch
            # format, so `html`, `review`, `terminal` and `oneline` join the
            # list the other seed tests already cover.
            "renderer": (
                "json",
                "markdown",
                "sarif",
                "junit",
                "pr-comment",
                "html",
                "review",
                "terminal",
                "oneline",
            ),
            "record": (
                "suppression-provenance",
                "exit-axis",
                # ADR-072's three, each a fact the JSON published and the
                # comment adapter dropped.
                "evidence-and-coverage",
                "finding-value",
                "entity-operation-rollup",
                "gating-count",
                # The renderer-parity matrix: every dispatch format states
                # each disposition count, itemises gating findings it shows
                # intact, and states the omission count of a truncated list.
                "disposition-counts",
                "gating-symbol",
                "truncated-list",
            ),
            "gate_scheme": (
                "legacy",
                "severity-error",
                "severity-demoted",
                # ADR-067 `breaks: accept`: an accepted break is off the gate in
                # every surface (test_accepted_break_gating_surfaces.py).
                "accepted-break",
            ),
            "contract": ("none", "in", "out", "mixed"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The between-formats half is asserted for the audit "
                    "document's suppression provenance and exit axes only. "
                    "No gate enumerates a report's semantic fields and "
                    "checks every projection carries each one, so a new "
                    "field added to one renderer alone is still possible."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
            KnownGap(
                description=(
                    "Nothing enforces that an axis declared on a BugClass "
                    "matches what its `seed_tests` actually exercise, in "
                    "either direction -- this entry has now been wrong both "
                    "ways: a `seed_tests` list pointing at the file the "
                    "assertions had moved out of, and a `renderer` tuple "
                    "omitting `sarif` while the seed test parametrized over "
                    "it. Overstating sends a reader to a test that does not "
                    "exist; understating sends them to write one that does. "
                    "Splitting a test module for a size "
                    "violation left this entry naming only the file the "
                    "suppression-provenance assertions had moved *out* of, "
                    "and no gate noticed: the declared record and renderer "
                    "axes stood with nothing behind them, and a contributor "
                    "following AGENTS.md's 'check BUG_CLASSES first' advice "
                    "would have been sent to the wrong file (Codex review, "
                    "P2). Fixed by hand here; the class of error is open."
                ),
                reference="docs/contribute/plans/bug-class-regression-testing.md",
            ),
            KnownGap(
                description=(
                    "FIXED (2026-10-31): both instances found by grepping "
                    "every `suppression_rule` reader are closed. (1) "
                    "Two-sided `sarif.py` now reads the run's "
                    "`DispositionLedger.rule_for` record through "
                    "`report.suppression_justification`, the same owner the "
                    "audit's SARIF and JUnit use, so its justification names "
                    "the rule, reason, source (suppression file, inline rule "
                    "or abicheck policy) and expiry, and its `properties` "
                    "equal the JSON `suppressed_changes[].rule` "
                    "(tests/test_sarif_suppression_disposition_sources.py). "
                    "(2) `cli_scan_baseline.py` was deleted with `scan`."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
            KnownGap(
                description=(
                    "FIXED (2026-10-28, see the write-up): the three residuals "
                    "the renderer-parity matrix pinned are closed. (1) Markdown "
                    "and the review digest escape symbol and type names in prose "
                    "and in code spans (`md_text`, plus the demangle pass), so "
                    "'<name>' and a backtick in a gating symbol read back intact. "
                    "(2) JUnit, the terminal Audit line and the HTML disposition "
                    "line state the acknowledged count (ADR-067 D5). The matrix's "
                    "cells are plain assertions now, so a regression fails them "
                    "directly; no separate canary remains for these residuals."
                ),
                reference=(
                    "docs/contribute/known-gaps/"
                    "renderer-parity-escaping-and-acknowledged-count.md"
                ),
            ),
        ),
    ),
    BugClass(
        id="report.unestablished_result_reads_as_success",
        invariant=(
            "A consumer that publishes a verdict from a report it did not "
            "read must publish 'no result established', never a passing one. "
            "Stated over the whole class of unusable documents rather than "
            "the one shape that prompted it: no file, zero bytes, truncated "
            "JSON, non-JSON text, valid JSON that is not an object, an empty "
            "object, and undecodable bytes are seven different ways to carry "
            "no result, and every one of them must fail the same way. The "
            "same rule governs a field the report was required to carry and "
            "did not -- 'I cannot establish that this axis failed' is not "
            "'this axis passed' -- but only where the report's own schema "
            "version and companion keys establish that it was owed: an "
            "absence that is legitimate under the emitting version must stay "
            "accepted, since failing those fails working runs rather than "
            "broken ones. Deliberately NOT extended to reconstructing an "
            "axis from rendered prose (a CLI notice, a summary line): that "
            "channel is forgeable by anything a run's own build step can "
            "print, and ADR-063 Track T8 retired it. The axis predicates "
            "therefore keep answering 'cannot tell' for an unreadable "
            "report; what must not happen is a consumer reading that as a "
            "pass."
        ),
        # Two prior escapes of this exact class, both recorded in
        # `action/run.sh`'s own comments: #1016 (a COMPATIBLE_WITH_RISK report
        # laundered into plain COMPATIBLE at exit 0) and #1210 (an audit-only
        # run, then a fully-suppressed one, each defaulting to COMPATIBLE
        # because the exit-0 path could not read its answer from the report).
        # Each was fixed for the shape it was found in; the mechanism --
        # `VERDICT="COMPATIBLE"` as the fallthrough for "the report did not
        # say" -- survived both, which is what makes this a class rather than
        # three incidents.
        # #1246 added two more members, both found by review rather than in
        # production, each reaching the fallthrough by a route the earlier
        # fixes did not model: the validation resolved the report through a
        # *fallback chain*, so a destination that did arrive answered for a
        # requested one that did not; and it judged a document by content
        # alone, so one left behind by an earlier run (or committed by a PR
        # author) read as this run's own output.
        # #1325 added the same class's *provenance* member. A `pull_request`
        # producer builds an ephemeral merge commit no API endpoint names, so
        # when a publisher asked which revision was analysed and the artifact
        # recorded none, the available answer -- the pull request's head --
        # was a plausible sibling of the right one and wrong in exactly the
        # case that matters. Substituting it is this class's fallthrough
        # wearing different clothes: an unestablished identity published as
        # an established one. It refuses now (`analysis-context-absent`), and
        # `require-provenance: false` is what a caller states to accept the
        # run head instead -- with `tested-sha-source` saying so, rather than
        # the two being indistinguishable.
        fixed_by=(1016, 1210, 1246, 1325),
        seed_tests=(
            # `aggregate --discovered-only` over a set with no usable report.
            "tests/test_aggregate_nothing_analyzed.py",
            "tests/test_action_report_query.py",
            "tests/test_action_unreadable_report_verdict.py",
            # ADR-073. Two more members of the same class, both found by
            # review rather than in production, and both in a *renderer*
            # rather than the Action's verdict query -- which is what makes
            # them this class and not a new one. `build_model` dispatched on
            # payload keys, so the `aggregate` fan-in document (which carries
            # none of them, and no `changes` array) fell through to the
            # `compare` adapter and rendered "No ABI changes" for a run
            # failing on every target in it; and a publisher that could not
            # post had no channel of its own to say so, so a publication
            # failure was indistinguishable from a clean result.
            "tests/test_pr_comment_aggregate.py",
            "tests/test_action_report_publication.py",
            # The same class's mirror image, found on a real PVXS build: a
            # finding the comparison layer stamped as *pre-existing*
            # (ADR-068 D3 `persistent`/`resolved`) read as one this pull
            # request made. Same mechanism -- the renderer asserting what
            # the comparison did not -- so it seeds the same class rather
            # than opening a new one.
            "tests/test_pr_comment_background_hygiene.py",
            # The generalized statement of the class, over a generated
            # cross-product rather than the reported inputs: an admitted
            # document must be answerable
            # (`TestAdmissionImpliesAnswerability`). Verified to catch three of
            # the six historical instances when each is reintroduced.
            "tests/test_action_report_verdict_vocabulary.py",
            "tests/test_action_report_destinations.py",
            # The provenance member above: an absent analysis context
            # refuses rather than substituting the PR head, and the three
            # states of `tested-sha-source` stay distinguishable.
            "tests/test_action_analysis_context.py",
        ),
        public_surfaces=("github-action",),
        axes={
            "unusable_document": (
                "absent",
                "zero_bytes",
                "truncated_json",
                "not_json",
                "json_array",
                "bare_scalar",
                "empty_object",
                "undecodable_bytes",
            ),
            "report_schema_version": ("absent", "pre_2_40", "2_40", "post_2_40"),
            "report_shape": (
                "compare_root",
                "nested_diff",
                "audit_exit_axes",
                # ADR-073: the fan-in document, whose absence from the
                # dispatch table is what made this axis worth enumerating in
                # the first place.
                "aggregate_document",
            ),
            # Where a report was asked for, and whether *this* run produced it.
            # A reader that resolves one destination for the whole request is
            # the same defect wearing a different hat: one artifact arriving
            # answers for another that never did.
            "requested_destination": (
                "primary_output_file",
                "stdout",
                "extra_args_write_json",
                "several_write_json",
            ),
            "authorship": ("written_this_run", "pre_existing_and_rewritten", "stale"),
            # Whether a document the reader ADMITS is one any consumer can act
            # on. Six findings on #1246 were this one shape, each fixed for
            # itself; the axis exists so the next admission rule without a
            # consumer fails a test instead of publishing COMPATIBLE.
            #
            # Only these two states are *reachable*, which is the point rather
            # than a gap (CodeRabbit review): on correct code no document is
            # admitted-and-unanswerable, so naming that as a third state to
            # exercise would describe a seed the matrix cannot contain. It is
            # the state the invariant forbids, and it is reached only under
            # mutation -- re-introducing three of the six historical findings
            # produces it in 46, 48 and 8 generated documents respectively,
            # which is how `TestAdmissionImpliesAnswerability` was verified to
            # generalize rather than merely to pass.
            "answerability": ("admitted_and_answered", "rejected"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Freshness is established from a (mtime, size) "
                    "fingerprint taken before the run, which cannot "
                    "distinguish 'not rewritten' from 'rewritten with "
                    "byte-identical content in the same nanosecond'. The "
                    "second is not reachable by an attacker who must also "
                    "make the run write that content, and the alternative "
                    "(unlinking a caller-supplied path before Click has "
                    "validated the invocation) was tried and reverted for "
                    "destroying real inputs -- see `action/run.sh`'s own "
                    "note. Recorded because it is a real limit of the "
                    "authorship axis above, not because a fix is pending."
                ),
                reference="action/run.sh",
                canary_test=None,
            ),
            KnownGap(
                description=(
                    "Scoped to a JSON report the caller explicitly requested "
                    "(`format: json` plus `output-file`). When the primary "
                    "format is not json, the Action injects an internal "
                    "`--write json=` sidecar for its own rendering; if that "
                    "one is missing, exit 0 still publishes `COMPATIBLE`, "
                    "which can understate a `BREAKING`/`API_BREAK` the "
                    "severity policy demoted to exit 0. Not closed by "
                    "widening the predicate: exit 0 is real evidence that the "
                    "tool's own gate passed, so failing the step there would "
                    "be wrong. It needs a verdict value distinguishing "
                    "'accepted, tier unverified' from 'accepted, compatible' "
                    "-- a change to the Action's declared `verdict` output "
                    "contract, so an ADR rather than an incremental fix."
                ),
                reference="action/AGENTS.md",
                canary_test=None,
            ),
            KnownGap(
                description=(
                    "Only the composite Action's own reader is covered. "
                    "`abicheck aggregate` reads the same report fields "
                    "(`_analysis_assurance_exit`) through an independent "
                    "implementation and is not held to this invariant yet; "
                    "neither is `buildsource/check_report.py`, whose "
                    "defaulting of a missing contribution to 0 is a "
                    "deliberate advisory-neutralization rather than an "
                    "instance of this class, but which shares the shape."
                ),
                reference="docs/contribute/known-gaps.md",
                canary_test=None,
            ),
        ),
    ),
    BugClass(
        id="report.refusal_reaches_only_the_primary_output",
        invariant=(
            "Every output an invocation requested describes the SAME "
            "outcome, and an operational refusal (not comparable, budget "
            "exhausted) is an outcome — not an excuse to write fewer "
            "documents than a completed comparison would. A secondary "
            "`-o FORMAT=DEST` target must never be silently absent, or keep "
            "a stale prior-run document, on a run that refused; the "
            "structured formats carry a null verdict plus the refusal "
            "reason so a consumer reads the operational outcome instead of "
            "inferring a generic missing-report error. Stated per format "
            "and per refusal kind against each format's own structural "
            "oracle, since file existence alone also passes for a stale "
            "document."
        ),
        # Real integration evidence: `compare -o review=r.md -o json=r.json`
        # on a not-comparable pair wrote the Markdown refusal and no JSON at
        # all. `_report_run_aborted` had accepted `secondary_writes` since
        # PR #1178 and every other abort path forwarded it -- the
        # comparability-refusal caller alone left it at the empty default,
        # so the wrapper consuming that sidecar reported its own
        # "missing comparison reports" usage error and the real reason was
        # lost exactly where it was needed.
        fixed_by=(1178, 1274),
        seed_tests=("tests/test_cli_comparability_gate.py",),
        public_surfaces=("cli",),
        axes={
            "secondary_format": (
                "json",
                "sarif",
                "junit",
                "markdown",
                "review",
                "html",
            ),
            "refusal_kind": ("scope_mismatch", "profile_mismatch"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Only the native `compare` refusal path is held to this "
                    "by a seed test. The release fan-out and `compat check` "
                    "have their own abort wiring; neither is covered here."
                ),
                reference="abicheck/cli_compare_release.py",
                canary_test=None,
            ),
        ),
    ),
    BugClass(
        id="report.release_level_finding_absent_from_a_format",
        invariant=(
            "A finding source that folds into the release verdict without "
            "belonging to a member (cross-library, probe matrix, release "
            "public surface) is named by every release output format, with the "
            "severity the gate gave it. A per-result format reads the one list "
            "of such sources, never the member pairs alone, so JUnit and SARIF "
            "cannot report a clean release beside a failing exit."
        ),
        # #1238: `oneline` left out the bundle and matrix findings behind the
        # verdict it printed. JUnit, SARIF, review and HTML each still missed
        # at least one source, because each kept its own list of them.
        fixed_by=(1238,),
        seed_tests=("tests/unit/report/test_release_global_findings_every_format.py",),
        public_surfaces=("cli",),
        axes={
            "source": ("bundle", "matrix", "public_surface"),
            "format": ("json", "markdown", "junit", "sarif", "html", "review"),
            "operand": ("live", "stored"),
        },
    ),
    BugClass(
        id="report.shared_display_budget_starvation",
        invariant=(
            "A bounded/compact rendering that caps how many items it shows "
            "must budget each displayed group independently. A single "
            "budget consumed in group-declaration order lets an earlier, "
            "less consequential group spend the whole allowance and render "
            "a later, more consequential one as entirely omitted — "
            "`compare`'s bounded review digest rendered a breaking removal "
            'as "all 1 omitted" whenever 12+ compatible additions '
            "preceded it. So: for every group and every input, a bounded "
            "rendering shows at least `min(len(group), cap)` of that "
            "group's entries, the shown count for one group never depends "
            "on the size of any other group, and the heading always states "
            "the group's complete count even when the body is capped."
        ),
        fixed_by=(1304,),
        seed_tests=("tests/test_surface_changes.py",),
        public_surfaces=("cli", "report"),
        axes={
            "group": ("additions", "removals", "modifications"),
            "cap": ("0", "1", "default", "larger-than-population"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Stated and property-tested for the surface-changes "
                    "section only. The review digest's other bounded lists "
                    "(`report/pr_comment_group_summary.review_group_note`'s "
                    "own group cap, `render_review`'s impacted-symbol "
                    "lists) each cap a single flat list rather than "
                    "several groups, so the starvation shape cannot arise "
                    "there today — but none of them is held to this "
                    "invariant by a test, so a future grouped list added "
                    "beside them would not be caught."
                ),
                reference="abicheck/report/pr_comment_group_summary.py",
                canary_test=None,
            ),
        ),
    ),
    BugClass(
        id="cli.default_format_unreachable_operand",
        invariant=(
            "A command's default output format must remain runnable for "
            "every operand shape the command accepts. Several `compare` "
            "operand shapes render a restricted format set and validate the "
            "*resolved* format, so a default outside that set does not "
            "degrade their output -- it makes every invocation of that shape "
            "a usage error before any comparison runs. Two corollaries the "
            "individual fixes kept getting wrong: the fallback must be "
            "decided per export *target*, since a directory-only export "
            "carries an extra document target the command inserted itself "
            "(set-level 'did the user pass -o' answers the wrong question); "
            "and it must apply only to a target the user never typed, or an "
            "explicitly requested format is silently rendered as a different "
            "one into the destination the user named."
        ),
        fixed_by=(1304,),
        seed_tests=("tests/test_cli_compare_default_format_reaches_every_operand.py",),
        public_surfaces=("cli",),
        axes={
            "operand_shape": (
                "single_pair",
                "directory_pair",
                "stored_bundle_facts_pair",
            ),
            "export_request": ("none", "directory_only", "explicit_unsupported"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Covers the three operand shapes `compare` dispatches "
                    "on. `compare --no-baseline` takes the same fallback "
                    "branch and has its own unsupported-format set "
                    "(`report/no_baseline_document.py`), but is not driven "
                    "by this module's parametrization."
                ),
                reference="abicheck/report/no_baseline_document.py",
                canary_test=None,
            ),
        ),
    ),
    BugClass(
        id="report.unobserved_population_counted_as_observed",
        invariant=(
            "A report may only count, and headline, what the comparison "
            "actually observed. A population the run carries but did not "
            "observe changing -- standing cross-source hygiene inventory "
            "present identically on both sides, a header-exclusion rule "
            "that matched nothing, an unrequested evidence depth -- is "
            "recorded and named as what it is, never folded into a counter "
            "or a coverage claim that reads as this comparison's own "
            "result. Corollary: when a gate and a report answer the same "
            "question (may this run be called source-depth?), they share "
            "one rule; two rules is how the report claimed a rung the gate "
            "would have refused."
        ),
        # The SVS reproduction: a byte-identical Linux ELF C++ rebuild
        # announced `NO_CHANGE: 32 risk (32 total)` (32 persistent
        # `exported_not_public` findings the verdict had already declined
        # to charge), reported `status: complete` at `effective_depth:
        # source` over headers plus the always-on header-only L5 graph with
        # `requested_depth`/`depth_satisfied` both null, and claimed the
        # declarations of headers it had parsed in full were unobserved
        # because every configured `--exclude-header` pattern was recorded
        # despite matching nothing.
        fixed_by=(1324,),
        seed_tests=(
            "tests/unit/report/test_change_inventory.py",
            "tests/test_analysis_assurance_unobserved_registry.py",
            "tests/test_abiforge_c_hidden_contracts.py",
            # Declared members nothing emits, counted as exported symbols.
            "tests/test_exported_symbol_count.py",
            "tests/test_c_selector_assurance.py",
            "tests/test_analysis_assurance_implicit_depth.py",
            "tests/test_header_exclusion_primitives.py",
            # A tag counted as a file, a depth understated, one declaration
            # counted once per library sharing its header.
            "tests/test_report_reads_as_written.py",
        ),
        public_surfaces=(
            "summary.change_inventory",
            "analysis_assurance.requested_depth_source",
            "AbiSnapshot.excluded_header_patterns",
        ),
        axes={
            "evolution_state": (
                "unstamped",
                "introduced",
                "resolved",
                "persistent",
                "not_evaluated",
            ),
            "depth_request": ("explicit", "implicit"),
            "exclusion_rule": ("matched", "unmatched", "mixed"),
        },
    ),
    BugClass(
        id="report.scalar_release_projection_drift",
        invariant=(
            "A block the scalar single-pair report derives from a shared "
            "computation must reach every cardinality that already runs that "
            "same computation. The release fan-out calls the identical "
            "`build_summary(result)` per member, so a member entry and a "
            "scalar report over the identical pair state the identical "
            "block — asserted field-wise over the scalar block's own key "
            "set, never over the one counter a fix happened to notice, so a "
            "counter added later is covered without editing the test. The "
            "release aggregate derives only from those already-stamped "
            "member blocks (never from display-filtered or display-capped "
            "findings, never re-derived from kind names), keeps every "
            "counter's documented meaning, holds the single-pair split's "
            "own conservation rule across the fold, keeps member totals "
            "distinguishable from release-global (bundle/probe-matrix) "
            "findings, counts a member with no completed comparison rather "
            "than summing it as zero findings, and is absent rather than "
            "all-zero when no member carries a block."
        ),
        # `summary.change_inventory` shipped in the scalar report from a
        # shared owner (#1324) while the release path — which already
        # computed the same `build_summary(result)` — copied two of its
        # fields into each member entry and dropped the inventory. Nothing
        # failed anywhere: the scalar module's own tests never reach that
        # hand-written projection boundary, so a release whose entire
        # displayed "risk" was standing hygiene still printed it as
        # observed change, in the JSON document, the oneline and the
        # Markdown table alike. Same shape as #753 -> #759: the defect was a
        # *missing* propagation, which produces no failing assertion to
        # find. The class is "a projection boundary that re-states a shared
        # computation by hand", not "this one counter".
        fixed_by=(1324,),
        seed_tests=("tests/test_release_change_inventory.py",),
        # `()`: the seed tests drive `add_member_review_summary`, the fold
        # and the three renderers directly, never through Click or
        # `abicheck.service`.
        public_surfaces=(),
        axes={
            "cardinality": ("scalar", "one_member_release", "multi_member_release"),
            "render": ("json", "oneline", "markdown"),
            "member_state": (
                "completed",
                "no_comparison_completed",
                "no_inventory_block",
            ),
            "evolution_state": (
                "unstamped",
                "introduced",
                "resolved",
                "persistent",
                "not_evaluated",
            ),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "The aggregate is verified over hand-built and "
                    "`add_member_review_summary`-stamped member entries and "
                    "through `release_json_document`, not through a real "
                    "multi-binary `compare` of a directory pair: no native "
                    "toolchain fixture in this workspace produces members "
                    "carrying cross-source hygiene findings. The JUnit and "
                    "full baseline-capture paths have their own data "
                    "requirements and deliberately do not carry this block; "
                    "whether either should is unevaluated."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
    BugClass(
        id="report.cross_producer_disagreement_on_one_symbol",
        invariant=(
            "Two findings about one export read one per-export decision, so "
            "they never contradict each other, and an export event is "
            "reported once: the hygiene twin folds into the existence "
            "finding and the verdict does not change (oneCCL/oneDNN)."
        ),
        fixed_by=(1492,),
        seed_tests=(
            "tests/test_export_existence_reconciliation.py",
            "tests/test_family_f2_route_parity.py",
        ),
        axes={"presence": ("old", "new", "both", "none")},
    ),
    BugClass(
        id="config.location_dependent_fingerprint",
        invariant=(
            "Recorded ownership rules depend on relative layout only, not on "
            "where each side's tree sits or whether a config supplied a "
            "project root."
        ),
        fixed_by=(1492,),
        seed_tests=(
            "tests/test_ownership_operand_anchor.py",
            "tests/test_family_f3_identity.py",
            "tests/test_family_f3_identity_cells.py",
        ),
        axes={
            "config": (
                "none",
                "no_roots",
                "dependency",
                "private_headers",
                "config_public_dir",
            )
        },
    ),
    BugClass(
        id="report.markdown_size_unbounded_by_finding_count",
        invariant=(
            "The Markdown report's size is bounded independently of how many "
            "non-gating findings the run carries: every list of findings that "
            "does not gate itemises at most a fixed number of rows and states "
            "the full count and the JSON field that holds the rest, every "
            "rendered name is clipped (a bare mangled symbol, the identity, "
            "far less aggressively than a demangled one), and the "
            "whole-document demangle pass clips the demangled half it adds "
            "while keeping the mangled spelling. Bounds come from one shared "
            "budget (`report/markdown_budget.py`), not per-section caps, and "
            "machine formats keep every finding."
        ),
        # SVS: a byte-identical C++ rebuild rendered 574 KB of Markdown
        # (785 KB against an older release) -- past a PR comment's 64 KiB --
        # because Additions, suppressed and not-evaluated findings were
        # itemised one row each, and the demangle pass grew every clipped
        # mangled name back into a multi-KB libstdc++ template name.
        fixed_by=(1751, 1766),
        seed_tests=(
            "tests/unit/report/test_markdown_report_budget.py",
            "tests/unit/report/test_review_group_bounds.py",
            "tests/unit/report/test_contract_conflicts_markdown_budget.py",
            "tests/test_report_kind_rollup.py",
            # Every human renderer of one 5,000-finding set (the HTML and the
            # root-cause Markdown view were unbounded): each stays under the
            # PR-comment budget and states the count of every finding it does
            # not itemise. Machine formats carry all of them.
            "tests/unit/report/test_renderer_size_budget.py",
            # The `--no-baseline` audit's findings and suppressed tables.
            "tests/unit/report/test_no_baseline_size_budget.py",
            # The release Markdown's Coverage Warnings section: a 28-member scan
            # with per-member variants renders the top distinct warnings and
            # states how many it omits; the JSON document is not touched.
            "tests/test_release_md_coverage_warning_grouping.py",
        ),
        axes={
            "section": (
                "hygiene",
                "deployment_risk",
                "additions",
                "not_evaluated",
                "suppressed",
                "contract_conflicts",
                "review_groups",
                "review_digest",
                "html",
                "root_cause",
                "no_baseline_findings",
                "no_baseline_suppressed",
            ),
            "finding_count": ("10", "500", "3000", "5000"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "Gating sections (Breaking, Source-Level Breaks, and any "
                    "section a severity setting raises to `error`) stay "
                    "itemised by product rule (`report/kind_rollup.py`): a "
                    "break is always listed. Their rows are clipped, so the "
                    "report is linear in the number of gating findings with a "
                    "bounded per-row cost, not bounded outright."
                ),
                reference="abicheck/report/kind_rollup.py",
            ),
        ),
    ),
)
