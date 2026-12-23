### Changed

- **Every finding now says what it means and what to do about it.** Each `ChangeKind`
  has its own consequence, consumer step and maintainer remedy (ADR-099), and all report
  formats use them. Review groups no longer repeat the description as the "consequence" or
  advise to "review the detailed finding". `recommended_action` now depends on what
  changed: a removed function reads `source_change_required`, because rebuilding does not
  help, and a risk that depends on consumer code reads `verify_consumer_usage`. Findings
  gain `remediation` and review groups gain `observed` (report schema 7.17). When evidence
  lowers a finding's grade, its `impact` gives the reason instead of a failure that was
  ruled out. SARIF `helpUri` now points at a generated reference page with a section for
  every kind; the old anchors did not exist. Several wrong or unclear impact texts were
  corrected, for example those of `func_noexcept_added` and `func_virtual_became_pure`.
  Verdicts, gates and exit codes are unchanged.
