### Performance

- The header graph's search for the headers clang cannot parse now asks a
  `-fsyntax-only` run instead of a full JSON AST dump at each step, then
  parses every header that passed in one dump. The answer is the same; a
  parse that still fails where the check passed falls back to the old
  per-group search. On oneDAL the check costs ~1 s against ~6 s for a dump
  and its read. The explicit-instantiation text pass moved to
  `abicheck/extract/headers/clang/explicit_instantiation_pass.py`.
