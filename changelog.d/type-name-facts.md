### Added

- A class, enumeration or class template that gains or loses `[[nodiscard]]`, and a
  typedef that gains or loses `aligned`, `may_alias` or `address_space`, is reported
  on both header backends.

### Fixed

- An alias that keeps its spelling and means another type is reported behind a
  pointer with CastXML, and through a using-declaration, a using-directive or a
  namespace alias with clang.
- A typedef respelled as the type it names is no risk when stored snapshots with
  headers are compared at `--depth binary`.
- With CastXML, a class template that converts to the operands of two operators is
  taken into account when the second operator is added.
