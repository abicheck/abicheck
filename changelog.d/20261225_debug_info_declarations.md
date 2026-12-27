### Fixed

- **Debug info without headers: functions.** `void` to a result that old callers
  can ignore, and `long` to `void *`, is `API_BREAK`, as with headers. A result
  in memory or on the x87 stack, a new result of a virtual function, and one of
  a function with another calling convention stay `BREAKING`, with headers too. An exported C symbol
  whose definition has another name (`.symver`, `alias`) is compared by that
  signature. The debug info does not state the declared type of the export, so a
  difference that uses the same registers is a risk.
- **Debug info without headers: members the library does not export.** A changed
  result type, constant type or constant value is reported as a risk. The debug
  info does not say whether a client has the definition. The result of a virtual
  member that a header declares is judged as with headers, because the library
  calls overrides that clients compiled.
- **Debug info without headers: a C function that left its namespace** is
  `declaration_renamed`, unless a using-declaration, a using-directive or a
  namespace alias of a header keeps the name. A C function in a versioned inline
  namespace no longer reads as a version bump.
- **Debug info without headers: private members.** A change to a private nested
  type is a risk when every member function is in the library, and is no longer
  dropped. A nested type that a source file defines is a risk whatever its
  access: clients have no definition of it. A private constructor that becomes
  `explicit` is compatible.
- **Debug info without headers: raised alignment** of an exported pointer or
  record variable is `var_alignment_changed`.
- **`typedef_removed`** from debug info leaves out aliases that only the compiler
  or the C library declares, such as `uint8_t`.
- **`rtti_inheritance_changed`** is compatible when the type descriptor names the
  same base at the same offset, now public.
