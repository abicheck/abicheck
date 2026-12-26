### Fixed

- A constant in a template pattern is compared by its value: `Arr<T, 1 + 1>` is no longer reported as another type than `Arr<T, 2>`.
- A macro written with C++ alternative tokens (`%:`, `<:`, `and`) is no longer reported as changed when it stands for the same tokens.
- A changed inline body is reported once when both headers and sources are read.
- A partial specialization written with `enable_if_t` is reported once, not a second time as a removed or changed record.
- A partial specialization that takes `_BitInt` through an alias template keeps its identity when the alias renames its own parameter.
- A written class template specialization whose objects are laid out differently is graded as an ABI break, not only as a source break.
- A pointer to an array or to a data member whose pointee gains or loses `const` is no longer graded as a function pointer that is called the same way.
