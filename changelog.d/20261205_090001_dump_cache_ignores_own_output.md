### Fixed

- `dump` no longer misses its own snapshot and header-AST caches on every rerun when `-o` is written under an include root (for example `dump -H dir/api.h -o dir/out.json`). The output file was hashed into the cache keys and changed each run; it is now left out. A repeat dump of a 190 MB snapshot drops from 20 s to 8 s.
