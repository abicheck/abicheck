### Added

- **A public header file that is gone, or no longer brings another one, is
  reported** — `PUBLIC_HEADER_REMOVED` and `PUBLIC_INCLUDE_REMOVED`
  (`API_BREAK`), `FOREIGN_INCLUDE_REMOVED` (`COMPATIBLE_WITH_RISK`) and
  `PUBLIC_HEADER_ADDED` (`COMPATIBLE`). A client names a file, so it can be
  rejected although every declaration is still there.
- **`FUNC_BECAME_CONSTEVAL`** (`API_BREAK`) — a public function that takes
  constant arguments only read as `NO_CHANGE` before.

### Fixed

- **Macros are compared for every public header, not for a single one** — with
  two or more headers (`-H DIR`, or `-H` repeated) no macro was compared at all.
  Including another system header no longer turns the comparison off either;
  only a system header whose text differs between the two sides does.
- **CastXML reads literal operators** — CastXML emits none, so
  `operator""_x` looked like an undeclared export. The Clang join now supplies
  them.
- **An assertion added to a template is a source break** — like a new
  requires-clause (`STATIC_ASSERT_CHANGED` reads `API_BREAK`), and one that is
  only removed is compatible.
- **A header-only function that became a function object is no binary break** —
  `CPO_KIND_CHANGED` reads `API_BREAK` when nothing exported the function.
- **A release number is told by the release its macros state** —
  `LIB_MAJOR`/`LIB_MINOR`/`LIB_PATCH`, `LIB_SUB_VERSION`, `LIB_PATCHLEVEL`,
  `LIB_DATE` and `"Lib 5.4.6"` are `PUBLIC_MACRO_VERSION_CHANGED` when they add
  up to a later release, no source break.
- **A callback type written with a renamed handle tag is a source break** — a
  frontend that resolves `typedef struct Dev_struct Dev` spelled every function
  pointer with the tag, and each read as `BREAKING`.
- **More reserved members and end marks are recognised** — `pdummy`,
  `_gtk_reserved1`, `m_padding`, `reserved8b`; `*_NB`, `*_CNT`, `*_LASTENTRY`,
  `FOO_N_BARS`.
- **A header that one side's parse dropped is no reachability change** — its
  declarations read as `PUBLIC_REACHABILITY_CHANGED` when the other side
  parsed the header.
