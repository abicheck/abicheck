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
