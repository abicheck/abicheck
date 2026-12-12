### Fixed

- Skip Clang AST probes when a cached derived result has already satisfied the caller.
- Reuse the Clang AST across hybrid header extraction and graph construction when they probe the same headers.
