### Fixed

- Capture unconstrained class-template partial specialization patterns with
  type parameters in Clang header snapshots. Compare declared members under
  their specialization's identity and leave vtable evidence uncollected
  for dependent patterns.
- Keep partial specializations with a direct concept in a `requires` clause
  distinct by their concept arguments, including named record tags and type
  parameter pack expansions.
- Recognize `requires` clauses that refer to a namespace variable template
  with type arguments, pack expansions, or enum constants.
- Preserve direct scalar bindings inside nested template arguments of partial
  specializations, including cases where argument order differs from the
  nested template's own parameter order.
- Preserve enum-valued and maximum unsigned arguments, nested `auto` bindings,
  and written nested arguments followed by compiler-supplied builtin defaults.
- Compare signed and unsigned dependent `_BitInt` patterns, including alias
  templates that forward the width.
- Retain documented type constraints and direct nullary constexpr predicate
  calls in class template partial specialization constraints.
- Keep direct C++20 class-valued parameter bindings in nested partial
  specialization arguments.
- Preserve Clang's folded Boolean values in enum initializers and implicit
  successor values.
- Ignore documentation comments copied into Clang's concept argument AST
  when comparing constraints on functions and deduction guides.
- Preserve enum-valued template arguments and maximum unsigned values in
  complete explicit specializations and instantiations.
