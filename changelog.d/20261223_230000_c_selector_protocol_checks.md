### Fixed

- **C typedef respellings are no longer ABI breaks.** A parameter, result,
  member, variable or alias respelled through a typedef to the same C type,
  such as `void *` to `handle_t`, now reads `abi_equivalent_type_changed`
  (exit 0) instead of a breaking type change (exit 4). If the typedef also
  changes a qualifier behind the pointer of a parameter or result, the report
  gives the qualifier finding that the direct spelling gives. A typedef that
  names another type is still a break. So is a record or another object type
  behind a pointer that is respelled through a typedef (`struct s *` to
  `s_t *`), also when the record is only declared, because the
  header frontends do not record attributes such as `aligned` on a typedef.
- **Opaque C handles no longer lower Clang assurance.** Headers whose only
  records are forward declarations (`struct db; int db_open(struct db *);`)
  reported a failed record layout pass and `partial` assurance with the Clang
  frontend. A declared record without a definition has no layout to find.
- **Uncompared public macros are named in the report.** When a macro is not a
  plain integer, as in `#define OPT_A (1 << 2)`, or when the two macro
  inventories are missing or have different contexts, `analysis_assurance.notes`
  says that a changed selector would not be reported. The note also names a new
  macro that hides a declared function, variable, type or tag. The verdict, exit code
  and assurance status do not change. Create new snapshots on both sides to
  leave header guards out of this note.
- **`va_list` parameters get the variadic scope note.** Functions such as
  `vprintf` carry the same undeclared argument sequence as an ellipsis. The note
  covers C functions exported by both ELF libraries and declared in both headers.
- **A macro that hides an enumerator is a reported value change.** Adding
  `#define OPT_A 5` next to `enum { OPT_A = 1 }` gives rebuilt clients another
  selector. The header comparison now reports `public_macro_value_changed`
  (`API_BREAK`, exit 2) instead of `NO_CHANGE`. An equal value gives no finding,
  and neither does `#define OPT_A OPT_A`. A macro whose value is not a plain
  integer is named in `analysis_assurance.notes`.
- **The Clang frontend sees through a top-level `const`.** It recorded no ABI
  fact for a parameter, result, member or variable of type
  `const long double`, `const char` or `void *const`, so
  `int f(const long double)` rebuilt with `-mlong-double-64` read `NO_CHANGE`
  (exit 0). It now reports `long_double_abi_changed` (exit 4), as the CastXML
  frontend does. The two frontends also agree that `const long` and
  `const long long` are the same on LP64. Create new Clang snapshots to use this.
- **A lost or gained `const` is kept when the type is also respelled.**
  `extern const double v` to `extern volatile double v`, and `typedef int t` to
  `typedef const int t`, read `abi_equivalent_type_changed` (exit 0) with
  CastXML. Both now keep their breaking type change (exit 4), because the object
  moves to or from read-only storage. This also holds for a pointer object
  (`void *const`) and for a name behind a namespace alias. A name that does not
  resolve is not taken as proof that nothing changed.
