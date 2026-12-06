### Fixed

- `--contract public` now includes an exported instantiation of a template declared in a public header when all its template arguments are public types (ADR-049 2026-12-06 amendment). Previously a change to such an instantiation, such as `Registry<Widget>::instance()` losing `STB_GNU_UNIQUE` (catalog case180), was excluded as non-public. Instantiations over private or internal arguments stay unresolved, not excluded.
