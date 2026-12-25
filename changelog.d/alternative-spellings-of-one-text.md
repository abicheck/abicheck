### Fixed

- A constant in a template pattern is compared by its value: `Arr<T, 1 + 1>` is no longer reported as another type than `Arr<T, 2>`.
- A macro written with C++ alternative tokens (`%:`, `<:`, `and`) is no longer reported as changed when it stands for the same tokens.
- A changed inline body is reported once when both headers and sources are read.
