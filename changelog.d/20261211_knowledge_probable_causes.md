### Added

- `compare` reports now link recorded findings to a witnessed cause:
  `knowledge.probable_causes` (report schema 7.15) and a Markdown "Probable
  causes" section. The first cause is the libstdc++ dual-ABI flip
  (`_GLIBCXX_USE_CXX11_ABI`): the `GLIBCXX_DUAL_ABI_CHANGED` finding together
  with the removed and added exports it re-mangled, the `abi:cxx11` tag changes
  and the churn heuristic's flip finding, with the witnessed consumer effect and
  the remedy. Report-only: findings, verdict and exit code are unchanged
  (ADR-098).
