### Fixed

- A run's own `-o` file under an include root now keys by name: its
  rewritten content is still ignored, but its appearance invalidates a
  parse that may have probed it with `__has_include`.
- A parse with no depfile (DPC++ multi-pass) witnesses its include roots'
  full content before the parse and stores nothing if they changed during
  it; that witness keeps run outputs' content.
- An in-process AST memo hit is now checked against its entry's dependency
  manifest, like a disk hit.
- The JSON budget pre-scan stops at the first chunk past the nesting limit.
- A parse that requested a depfile but got none stores nothing when a file
  under an include root changed during the parse (stat witness).
- The in-process AST handoff carries its parse's own dependency check, so
  a self-healed (C to C++) parse whose disk entry sits under another key is
  still revalidated before reuse.
