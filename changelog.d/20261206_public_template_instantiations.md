### Fixed

- `--contract public` now includes an exported instantiation of a template declared in a public header when all its template arguments are public types (ADR-049 2026-12-06 amendment). Previously a change to such an instantiation, such as `Registry<Widget>::instance()` losing `STB_GNU_UNIQUE` (catalog case180), was excluded as non-public. Instantiations over private or internal arguments stay unresolved, not excluded.
- A template instantiation over a global-scope public type (`Box<Widget>`) is now admitted when a namespaced public type shares its name (`other::Widget`), provided the public headers declare the global `Widget`. Previously the shared bare name left it unresolved.
