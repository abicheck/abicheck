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
- A parse that requested a depfile but got none is held to the same
  pre-parse content witness as a DPC++ parse.
- The in-process AST handoff carries its parse's own dependency check, so
  a self-healed (C to C++) parse whose disk entry sits under another key is
  still revalidated before reuse.
- A header AST loaded from disk and handed to the next consumer is now checked
  against the dependency manifest that was valid when it was loaded, not the
  current sidecar. A newer AST published under the same key can no longer
  validate a stale handoff.
- An AST shared through the request's acquisition table is re-checked
  against its dependency manifest before each hand-out. A stale one is
  discarded and parsed again.
- A dependency edited while its digest is being taken no longer produces
  a manifest: the timestamp check now runs after the digest.
- A header AST shared within one request is checked against the parses its
  own production used -- a CastXML result's clang joins included -- not the
  manifest last recorded for its cache path, and one whose dependency
  capture failed is never shared.
