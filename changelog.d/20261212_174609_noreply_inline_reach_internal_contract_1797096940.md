### Fixed

- Under the `public` contract, an export that a public inline or template body
  calls, takes the address of or reads is now in contract even when it lives in
  an internal namespace or is an instantiation no public declaration names
  (ADR-049's 2026-12-12 amendment). Retyping `detail::ops<int>::apply` reached
  from `box<T>::run`, `detail::apply<int>` reached from a dependent call, or the
  `table::init_impl<detail::default_host_policy, float>` instantiation a public
  constructor template calls broke consumers (`undefined symbol`) while
  `compare` exited 2 or 0; on the clang frontend it now exits 4. Operator
  templates reached through argument-dependent lookup are covered too, and a
  broad suppression rule no longer hides a reached export's break. A resolved
  call admits only the overload or instantiation the compiler selected, never
  an uncalled sibling, and an export whose operator name carries a GNU ABI tag
  (`_ZN6detail1XplB2v2Ei`) is now parsed as an entity name. The clang
  header backend records the reached entities as the
  `abicheck.cxx_inline_reach` snapshot fact. The castxml frontend, which sees
  no function bodies, keeps its earlier answer and reports the scope note
  `inline-reach-not-collected` with reduced surface-scope confidence.
