### Fixed

- **HTML report: the "Library Files" table is readable** — its text inherited
  the header's white on a white panel. Every panel now sets its own text colour.
- **PR comment: names with angle brackets are visible** — a review group such as
  `<surface>`, and `Box<int>` in a finding's detail, impact or fix text, was
  dropped by GitHub as an HTML tag.
- **Annotations and SARIF no longer point at files that do not exist** — an
  evidence tag such as `[L5_SOURCE_GRAPH]`, or a compiler pseudo-file such as
  `<built-in>`, was emitted as the file of the finding. A path followed by a tag
  now yields the path.
- **PR comment: the analysis depth is the one the run reached** — it reads
  `analysis_assurance.effective_depth` (`binary`, `headers`, `build`, `source`)
  instead of the header tier, and lists the collected build and source evidence.
  A partially collected layer is named as incomplete.
- **Release PR comment: a declaration several libraries share is counted once**
  — one function removed from a common header counted once per library in "What
  changed". The table states how many findings repeat it; `change_counts` in the
  JSON report is unchanged.
