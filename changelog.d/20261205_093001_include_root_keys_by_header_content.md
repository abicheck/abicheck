### Fixed

- Reports, logs and snapshots written under a project include root (`.json`, `.log`, `.zst`, `.sarif`, …) no longer invalidate the snapshot and header-AST caches each time they are rewritten. A root now enters the cache key by its header content plus every file's name; a non-header file the parse actually read is validated through the entry's dependency manifest, and a parse with no depfile records the root's full content instead.
