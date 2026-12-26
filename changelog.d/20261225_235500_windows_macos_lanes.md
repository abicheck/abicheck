### Fixed

- A nested template argument with the same name as the slot's own type (`detail::Box<int>` inside `api::Box<int, detail::Box<int>>`) resolves to its own record. It could resolve to the outer one.
- Two units that define an enum once as empty and once with enumerators are recorded as conflicting in either order.
- `--gcc-options` with a quoted value that contains `-fpack-struct` no longer counts as a packed build.
- The GCC plugin refuses a compiler of the same version that was configured with another sysroot. Only the installation prefix may differ.
- `--contract public` on a DLL or dylib: a public class's destructor that stops being exported now reads as a break. Only the ELF export table was asked for it, so the removal was reported as a risk.
- On a Windows clang, the header graph of a MinGW library is parsed for the library's own C++ ABI also when the headers declare none of its exports. It was parsed for the MSVC ABI.
- The castxml backend names libc++'s `std::vector<int>` correctly. It took part of a member's mangled name into the scope, and the dump left out a type that only a field or a base class names.
- A Mach-O library dumped without headers holds its data exports as variables. It held each export as a function, so `vtable for X` and `typeinfo for X` read as "function became an object" when only one side had headers. A stored snapshot is corrected when it loads.
- A comparison with a library built with `-gdwarf-2 -gstrict-dwarf` no longer stops with `SemanticIrAuthorityError` when the other side defines more typedefs.
- A function template that gained a mandatory parameter is a source break again when CastXML reads the headers. It was demoted to a risk as if no header had been read.
- One edit of a partial specialization is one finding again when clang reads the headers. The changed members were reported a second time as `type_field_removed`.
