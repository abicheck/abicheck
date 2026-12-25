### Changed

- **Edits of header-only definitions are source breaks, not binary ones** — a
  constant, inline function or file-scope `static` function that no library
  exports is compiled into each client. Its changed type, return type,
  cv/ref-qualifier or `static` now reads `API_BREAK` instead of `BREAKING`, in
  both header backends; an exported definition keeps `BREAKING`. A change
  between `static inline`, `inline` and `constexpr` alone is no longer reported,
  and a C or C++ `static inline` helper that becomes an exported function is
  `COMPATIBLE`.
- **Constants are compared by their evaluated value** — every public integral,
  `bool` or enumeration constant, static data members included, is evaluated by
  the compiler. `16`, `1 << 4` and `kA * 2` are equal, and a constant whose text
  is unchanged but whose value moved (`constexpr int kV = size();`) now reports
  `constant_changed`. A template parameter's default is compared the same way,
  including `std::enable_if_t<...>` against `typename std::enable_if<...>::type`.
- **A constant that moves between a macro, an enumerator and a constant object is
  one finding** — with the same value it is the new
  `public_constant_form_changed` (`COMPATIBLE_WITH_RISK`), not a removal; with
  another value it is one value change. In C, a move to a `const` object stays a
  removal, because it is no longer a constant expression.
- **A new result with unnamed parameters is proven call-preserving** — `void
  f(int)` that becomes `int f(int)` no longer needs parameter names in the header
  to read `API_BREAK`, and `void f(int)` that becomes `bool f(int)` or returns
  any other scalar in one register is proven too.

### Fixed

- **`consteval` and template `constexpr` edits are reported** — a function that
  becomes `consteval` reports the new `func_became_consteval` (`API_BREAK`), and a
  function template or class-template member that loses `constexpr` reports
  `func_constexpr_removed`. Both read `NO_CHANGE` before.
- **CastXML keeps same-named `static` functions of two namespaces apart** — they
  shared one key, so a change of one could read `NO_CHANGE`.
