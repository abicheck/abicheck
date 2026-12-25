### Fixed

- `--contract public` on a DLL or dylib: a public class's destructor that stops being exported now reads as a break. Only the ELF export table was asked for it, so the removal was reported as a risk.
- On a Windows clang, the header graph of a MinGW library is parsed for the library's own C++ ABI also when the headers declare none of its exports. It was parsed for the MSVC ABI.
- The castxml backend names libc++'s `std::vector<int>` correctly. It took part of a member's mangled name into the scope, and the dump left out a type that only a field or a base class names.
