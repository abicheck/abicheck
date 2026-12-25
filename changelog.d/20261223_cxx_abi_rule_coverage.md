### Added

- **Seven change kinds for C++ rules that were compared by nothing.** `array_cookie_changed`, `tls_constant_initialization_lost` and `enum_underlying_signedness_changed` are binary breaks. `using_declaration_removed`, `namespace_alias_changed`, `base_member_hidden` and `deleted_overload_added` are source breaks.
- **Templates and lambdas are compared as written.** Changes to a class, function, variable or alias template that no header instantiates, and to the call operator of a variable that holds a lambda, are reported with both header backends. Renaming a template parameter is not a change.
- **C++20 module interfaces.** `module_export_removed` reports a type, variable, alias, enumeration, concept or template that a module interface stops exporting. A type the interface declares without exporting counts as private.
- **Contract attributes** (`nodiscard`, `noreturn`, `pure`, `const`) are compared for C++ functions.

### Fixed

- **Every header backend completes the class-template specializations a header names** without instantiating them, so their layout is compared with CastXML, Clang, the hybrid backend and native GCC.
- **`using detail::Box;` publishes the specializations of `Box` too.** A layout change in `detail::Box<int>` was treated as outside the public contract, and is now reported.
- **Constructors of different specializations are different overload sets.** `overload_set_rerouted` no longer compares those of `Box<int>` with those of `Box<long>`.
- **Mach-O targets** report hidden base members, dropped using-declarations and attribute changes like ELF targets do. The `_` that Clang puts before a symbol there no longer hides the declaration.
- **A function template whose return type alone changed** is reported as `func_return_changed`, not as a parameter change.
- **One by-value transport change is one finding.** `value_abi_trait_changed` is no longer added to the `calling_convention_changed` that names the same function.
- **A destructor's deduced `noexcept`** is no longer read as `noexcept(false)`. Only a destructor that starts to throw is reported.
- **An implicit member replaced by an equivalent declared one is not a removal.** A move served by the copy operation, `S()` replaced by `S(int = 0)`, and `~S` that became user-provided no longer produce a source break. The clang backend now reports the implicit members a class really loses.
- **Declaring a destructor that overrides a virtual one** no longer reports a new virtual method.
- **Removing a variable or an in-class constructor the library never exported** is a source break, not a binary break.
- **Deleting every copy and move constructor** of a class passed or returned by value is reported as a calling-convention break with both header backends.
