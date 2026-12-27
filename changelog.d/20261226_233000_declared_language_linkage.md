### Fixed

- **A header that loses `extern "C"` beside an unchanged library is reported** —
  with the CastXML frontend `compare` answered `NO_CHANGE`, because a function was
  recorded with the linkage of the library's C name and the header's own
  declaration was dropped. Without `compile.lang`, dropping the whole
  `#ifdef __cplusplus` guard was missed by both frontends. Both now report
  `func_language_linkage_changed`. A snapshot keeps the declared linkage as the
  optional `abicheck.declared_language_linkage` fact; one written before has none
  and gets no such finding.
- **`func_language_linkage_changed` is graded by the exported symbols** — it was
  always `BREAKING`. It is now `API_BREAK` while the library still exports the old
  name, since programs already built keep working and only new builds fail to link,
  and `COMPATIBLE` when callers of both releases bind. It stays `BREAKING` when the
  old name is gone.
