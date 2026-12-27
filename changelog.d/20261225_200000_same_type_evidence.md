### Fixed

- **Same type, different format** — a finding is no longer dropped as "one type, two spellings" when the two sides give the type different formats (`-mlong-double-64`), when it names a format or a lambda kind instead of a type, or when a frontend does not record the difference (a member function pointer's `&` with CastXML, a template passed as an argument with Clang). `noexcept` is compared where it stands, and `noexcept(false)` equals none.
- **`aggregate_initialization_lost`** — also reported when a class gains a private or protected data member, which can fit into its padding.
- **`enum_underlying_signedness_changed`** — not reported for an enum that became scoped or unscoped and whose sign is the one the compiler picks for its enumerators.
- **`mandatory_template_param_added`** — the arguments one use of a template with a parameter pack writes are no longer counted as parameters.
- **Data size** — known with the CastXML frontend for a class without tail padding even when it is unknown whether the class is a POD.
- **Persistent hygiene findings** — a finding present on both sides that is graded compatible no longer raises `NO_CHANGE` to `COMPATIBLE`.
