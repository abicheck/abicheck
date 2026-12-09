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
