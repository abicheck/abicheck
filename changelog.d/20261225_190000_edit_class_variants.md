### Fixed

- A `static inline` header function that the library starts to export is reported as compatible (`func_lost_inline`), in C and in C++. It read as a broken `static` member or a changed language linkage (CastXML), or as a removed function beside an added one (Clang).
- The Clang backend keeps the parameters of a returned pointer to a pointer to function: `int (**f(int))(int)` → `int (**f(int))(double)` compared as no change.
- `const` or `volatile` inside the declarator of a returned or accepted pointer to a function pointer (`int (**)(int)` → `int (*const *)(int)`), and on a pointer to array the Clang backend read off a result, is reported as a pointee qualifier change.
- CastXML lays out a class template specialization whose argument is a function type, a pointer to function or member function, or `std::nullptr_t`; its layout was reported as unverifiable.
- The Clang backend measures a class nested in a class template specialization (`Host<int>::Rec`). A member that padding absorbs no longer reads as a break, and the template pattern does not repeat what a measured instance shows.
- `char8_t` in a data member or a result that becomes `unsigned char`, or the reverse, is no longer an ABI break: no symbol holds that type. A pointer to it stays a source break.
- The Clang backend records the representation of `char8_t`, `char16_t` and `char32_t`, so a change to the integer type of the same layout is graded as with CastXML.
- A parameter's own `const` on a callback (`int (*const cb)(Rec)`) no longer changes the dependency role of `Rec`.
- `std::nullptr_t` and the other scalar `std::` aliases as arguments of a library's own template are not reported as standard library types passed by value.
- CastXML reads `const` array members, and a renamed `std::nullptr_t` member and a union alternative of the same representation are graded as they are for other types.
- With CastXML, a declaration in an inline namespace keeps its calling convention, callback alias, exception specification, vector type, friend templates and base class. An override or a covariant result there no longer reads as an ABI break.
- A changed template in an inline namespace is reported once with the Clang backend, not a second time as an ABI break under its unqualified name.
- CastXML reads a raised alignment on an `extern "C"` variable in a C++ header; it compared as no change.
- With the Clang backend, a class nested in a class template that the header uses only in signatures is no longer taken for opaque, so its layout changes are reported.
- A `static` object in a public header is not reported as a missing export (`public_not_exported`).
- A constructor that takes the implicit default constructor of a class template away is reported (`inline_function_removed`) with the Clang backend, and with CastXML also where the header instantiates nothing.
