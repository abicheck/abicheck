### Fixed

- **Clang records defaults of declaration-only class templates** — a primary
  template that is only declared (`template <class T> struct Traits;`,
  completed by explicit specializations) dropped its
  `template_param_defaults_fact`, so every run over such headers read
  `partial` assurance ("1 class template pattern(s) ... carry no recorded
  defaults") and a changed default on one went unreported. The template-
  defaults assurance note now also names the templates it counts. The extractor generation change is
  deferred to release preparation; re-dump stored clang snapshots then.
