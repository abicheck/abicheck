### Fixed

- **An added overload with defaults that makes plain calls ambiguous is an API
  break** — adding `f(int, opts = {})` beside `f(int)` rejects every `f(1)`.
  `OVERLOAD_AMBIGUITY_INTRODUCED` now reports it at `API_BREAK`, for templates and
  constructors too. It was a warning or an ordinary addition.
- **Parameters of one type that trade places are not a rename** — `f(float alpha,
  float beta)` becoming `f(float beta, float alpha)` now reports
  `FUNC_PARAMS_CHANGED` instead of `PARAM_RENAMED`.
- **A versioned namespace kept beside the new one is not a break** —
  `INLINE_NAMESPACE_VERSION_BUMPED` no longer fires when the new library still
  declares every old name, or for a function that was never exported.
  `SYMBOL_RENAMED_BATCH` also leaves out functions that were never exported.
- **A C function that changes its namespace is a source break** — its symbol does
  not name the namespace, so the move was not reported at all.
- **A `void` C function that gains a result is an API break also when it takes a
  `float`**, and so is a reordering of parameters that leaves every argument in
  its register on Linux x86-64. Both were reported as `BREAKING`.
- **A header-only function reached through a namespace alias is not removed** —
  `namespace v1 = v2;` keeps `lib::v1::f` valid.
- **`[[nodiscard]]` on a function template is reported** as
  `FUNC_CONTRACT_ATTRIBUTE_ADDED` or `FUNC_CONTRACT_ATTRIBUTE_REMOVED`.
