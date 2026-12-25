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
  `public_constant_form_changed`; the opposite move stays a removal.

### Fixed

- **An aggregate that gains an empty base reports `API_BREAK`** — `S{1, 2}` no
  longer compiles when a base takes the first place of the initializer list, or
  when a member moves to a base. The finding read as a risk before.
- **A using-declaration that leaves together with its private base is reported**
  — `using P::g;` was ignored when the new class no longer had the base `P`.
- **Floating constants are compared by value** — `0.5` and `1.0 / 2` are equal in
  both header backends, in C and C++, for any constant initializer.
- **A private name is not used by its homonym in another class** — an edit of an
  unused private enumeration, type or constant was reported when another class
  declared the same name.
- **`friend struct B;` no longer declares a public class** — the Clang backend
  reported `type_removed` for a class that only a friend declaration names.
