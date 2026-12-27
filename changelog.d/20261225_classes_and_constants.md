### Changed

- **A removed inline function is a source break even when the library exported a
  copy** — each program compiles its own copy of a C++ function whose body the
  header gives, so losing the library's symbol unbinds nobody. The removal, and a
  changed parameter list or qualifier, now read `API_BREAK` instead of
  `BREAKING`. A member of an `extern template` instance, a `gnu_inline` or C
  `inline` function, an `inline` declaration without a body, and any function of
  a PE library keep `BREAKING`.
- **A C constant that becomes a macro or an enumerator is one finding** — with
  the same value `static const int kMax = 16;` to `#define kMax 16` reports
  `public_constant_form_changed`; the opposite move stays a removal. Floating
  constants and constant character arrays that become a macro are matched too,
  in C and C++.
- **A renamed class with only inline members is a source break** —
  `symbol_renamed_batch` reads `API_BREAK` when each renamed function was header
  code, or an exported copy of it, as its removal does.
- **Appending a virtual function to a `final` class is harmless only when no
  client names its vtable** — a client that copies the class, or destroys it
  with a destructor that is not trivial, names the table, and GCC then gives the
  program a table of the old length. These cases read `BREAKING` again.

### Fixed

- **An aggregate that gains an empty base reports `API_BREAK`** — `S{1, 2}` no
  longer compiles when a base takes the first place of the initializer list, or
  when a member moves to a base. The finding read as a risk before. The same
  holds for reordered empty bases and for class templates, which the two header
  backends now grade alike.
- **A using-declaration that leaves together with its private base is reported**
  — `using P::g;` was ignored when the new class no longer had the base `P`. It
  stays silent only when the class still gives clients an equal member: a
  private or deleted one, another type, or another enumerator value is
  `using_declaration_removed`, and a member of a new public base or with an added
  default argument is not.
- **Floating constants are compared by value** — `0.5` and `1.0 / 2` are equal in
  both header backends, in C and C++, for any constant initializer.
- **A private name is not used by its homonym in another class** — an edit of an
  unused private enumeration, type or constant was reported when another class
  declared the same name.
- **`friend struct B;` no longer declares a public class** — the Clang backend
  reported `type_removed` for a class that only a friend declaration names, and
  so did the CastXML backend for a class that is never defined.
