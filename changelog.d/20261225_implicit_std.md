### Fixed

- **A special member is lost only with the operation it provided** — with the
  Clang header backend, dropping a spelled destructor, copy operation or
  `= default` constructor that the compiler then generates is no longer
  `func_removed`, and neither is the implicit constructor of a class the new
  header is first to use. With CastXML, an implicit move that comes back is no
  added overload, and the implicit members of a class that entered an inline
  namespace are not parameter changes. A lost export, or an operation the class
  stops offering, is reported as before.
- **A `noexcept` lost by a move constructor is found with CastXML** — a class
  that also spells its copy constructor no longer hides the specification.
- **Using a dependency's type is not declaring it** — a typedef, enum or record
  of a system header that only one side uses is no longer `typedef_removed` or
  `type_removed`, and a `std::` specialization that one side only names is not
  compared with the complete one, which read `type_base_changed`.
- **A library's own header under `/usr/include` is not a system header** — with
  `-H /usr/include/foo/api.h`, changes to declarations of
  `/usr/include/foo/types.h` were set aside as system-header changes. They are
  now compared.
- **A return type that became `std::string` is `func_return_changed`** — it was
  reported as a `_GLIBCXX_USE_CXX11_ABI` flip (`glibcxx_dual_abi_changed`,
  `abi_tag_changed`) that did not happen.
- **Implementation-only use of standard containers stays compatible** — a weak
  `std::` instantiation in the export table is no longer a risk with headers,
  its message no longer calls the runtime statically linked, and typedefs inside
  the standard library no longer read as changed handles or as template
  parameters added to `std::tuple`.
