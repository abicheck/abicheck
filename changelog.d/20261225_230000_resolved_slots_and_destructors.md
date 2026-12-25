### Fixed

- A dump keeps the standard-library record that a public field, parameter,
  return type or variable uses when the record's name states defaulted template
  arguments, such as `std::vector<int, std::allocator<int>>` for `vector<int>`.
  Such records were dropped, so their layout was not compared.
- Comparing a header baseline stored by an earlier version with a new dump no
  longer reports `func_noexcept_added` for every destructor that has no
  exception specification. The stored value now loads as not observed.
