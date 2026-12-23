### Added

- **Seven change kinds for C++ rules that were compared by nothing.** `array_cookie_changed` and `tls_constant_initialization_lost` are binary breaks. `using_declaration_removed`, `namespace_alias_changed`, `base_member_hidden`, `deleted_overload_added` and `enum_underlying_signedness_changed` are source breaks.
- **Templates and lambdas are compared as written.** Changes to a class, function, variable or alias template that no header instantiates, and to the call operator of a variable that holds a lambda, are reported with both header backends. Renaming a template parameter is not a change.
- **Contract attributes** (`nodiscard`, `noreturn`, `pure`, `const`) are compared for C++ functions.

### Fixed

- **CastXML completes the class-template specializations a header names** without instantiating them, so their layout is compared.
- **A destructor's deduced `noexcept`** is no longer read as `noexcept(false)`. Only a destructor that starts to throw is reported.
- **An implicit member replaced by an equivalent declared one is not a removal.** A move served by the copy operation, `S()` replaced by `S(int = 0)`, and `~S` that became user-provided no longer produce a source break. The clang backend now reports the implicit members a class really loses.
- **Declaring a destructor that overrides a virtual one** no longer reports a new virtual method.
- **Removing a variable or an in-class constructor the library never exported** is a source break, not a binary break.
- **Deleting every copy and move constructor** of a class passed or returned by value is reported as a calling-convention break with both header backends.
