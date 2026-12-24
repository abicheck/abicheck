# ADR-099: Explanations and Advice per Finding

**Date:** 2026-12-23
**Status:** Accepted — implemented

## Context

A finding has to answer three questions: what does this mean for consumers, what
does a consumer do, and what does the maintainer do. Before this decision:

* review groups, which lead the default `compare` output, repeated the finding's
  description as its "consequence" and advised "Review the detailed finding and
  its evidence" for almost every group (1001 of 1104 on the example catalog);
* `recommended_action` was derived from the verdict alone. A removed function
  asked for a recompile, which cannot work while the source still calls it, and
  every `API_BREAK` read `recompile_required`, although recompiling is what fails;
* impact texts describe a kind's default case. A finding that evidence had graded
  lower, such as a function dropped from the headers but still exported, still
  promised a loader failure.

## Decision

**D1 — Every kind has advice, as catalog data.** `model/change_catalog/guidance*.py`
gives each `ChangeKind` one consumer action and one maintainer sentence. Kinds
with the same remedy share a row. A missing or duplicate kind fails a test.

**D2 — One owner resolves a finding.** `policy/explanation.py` turns a change, its
verdict and its evidence status into consequence, consumer action and remedy.
JSON, SARIF, Markdown, HTML, text, the PR comment and release member summaries
read it. Renderers decide nothing.

**D3 — An evidence-based downgrade changes the explanation.** When a rule recorded
a lower grade (`modulation_rule`/`modulation_reason`), the consequence states that
reason, in prose, instead of the default failure. A user's policy is not evidence:
accepting a break never rewrites what the break does.

**D4 — `recommended_action` is the consumer's step.** It gains
`source_change_required` and `verify_consumer_usage`. The verdict only rules out
steps that do not fit it: `COMPATIBLE` never asks for work.

**D5 — One reference page.** `docs/reference/change-kind-explanations.md` is
generated from the same data, with one anchor per kind. SARIF `helpUri` points at
it; it pointed at anchors that did not exist.

## Consequences

* Report schema 7.17. The change is additive in shape, but some findings carry a
  different `recommended_action` value than before; the schema history has the
  migration note. Verdicts, severities, gates and exit codes are unchanged.
* A new `ChangeKind` needs a guidance row.
* `remediation` is prose and may be reworded in any release.
* Kinds whose `observable_at` is `UNCLASSIFIED` (ADR-093) stay so. They are facts
  about bundles, Python, SYCL deployment or the analysis itself, which the
  evidence taxonomy does not cover. They have a documented evidence tier instead.

## Alternatives considered

* **Fix the wording per verdict.** Rejected: whether a rebuild helps depends on
  the kind, not on the verdict.
* **A new field for the consumer step, leaving `recommended_action` as it was.**
  Rejected: the old value would stay wrong, and every consumer would have to
  learn which of two fields to trust.
