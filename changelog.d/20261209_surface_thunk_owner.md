### Changed

- ADR-096 surface coverage credits a C++ thunk symbol (`_ZTh…`, `_ZTv…`,
  `_ZTc…`) to the class it adjusts into, so a changed thunk on a class a
  finding already reports no longer counts as an unexplained surface
  difference. A thunk into a class-template specialization stays
  unexplained.
