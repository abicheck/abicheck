### Fixed

- Linux x86-64 comparisons can verify a covariant thunk's virtual-base result
  against the secondary vtable geometry. A changed adjustment reports a
  binary break when the retained thunk demonstrably uses the changed word.
