### Fixed

- Capture unconstrained class-template partial specialization patterns with
  type parameters in Clang header snapshots. Compare declared members under
  their specialization's identity and leave vtable evidence uncollected
  for dependent patterns.
