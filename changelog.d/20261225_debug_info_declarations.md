### Fixed

- **Debug info without headers: functions.** `void` to a result that old callers
  can ignore is `API_BREAK`, as with headers; a result in memory or on the x87
  stack, and any result of a virtual function, stays `BREAKING`, with headers
  too. An exported C symbol whose definition has another name (`.symver`,
  `alias`) is compared by its signature.
- **Debug info without headers: members the library does not export.** A changed
  result type, constant type or constant value is reported as a risk. The debug
  info does not say whether a client has the definition.
- **Debug info without headers: a C function that left its namespace** is
  `declaration_renamed`, unless a using-declaration keeps the name. A C function
  in a versioned inline namespace no longer reads as a version bump.
- **Debug info without headers: private members.** A change to a private nested
  type is a risk when every member function is in the library, and is no longer
  dropped when inline code can use it. A private constructor that becomes
  `explicit` is compatible.
- **Debug info without headers: raised alignment** of an exported pointer or
  record variable is `var_alignment_changed`.
- **`typedef_removed`** from debug info leaves out aliases that only the compiler
  or the C library declares, such as `uint8_t`.
- **`rtti_inheritance_changed`** is compatible when the type descriptor names the
  same base, now public.
