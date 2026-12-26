### Fixed

- **A changed type behind an alias is shown as C++ writes it** — a finding about
  an alias, parameter, return, field or variable now says `void (*)(int)`
  instead of the internal `{(int)->void}*`, and a changed parameter list is
  reported once.
- **`noexcept` behind an alias is no longer lost with CastXML** — a parameter
  whose alias moves to another alias that differs in `noexcept` alone keeps its
  `func_params_changed`.
- **A typedef declared after a function no longer takes its return type over** —
  the Clang header backend read `T f();` with a `T` that the same namespace
  declares further down.
- **`va_list` is not any pointer** — a C parameter that changes between `va_list` and `void *` is `BREAKING` again.
- **A destructor whose body the header gives** — losing the library's copy of it is `API_BREAK`, like the other inline members.
- **`const` on a pointed-to member function type** — it makes another function type, so the parameter change is `BREAKING`.
- **`typedef int bool;` in a C header** — the Clang header backend reads the name as the header's own type, so a change to `_Bool` stays `BREAKING`.
