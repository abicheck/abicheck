### Fixed

- A field removed from a class inside a class template is reported when the
  header names the instance in a declaration only, with both header frontends.
- With CastXML, a changed body of one overload of a `static` header function is
  reported (`inline_body_changed`), also inside an inline namespace.
- A `static` header function that becomes `constexpr` or `inline` is no longer
  reported as `func_became_inline`: it had no symbol to lose.
- A field written through an alias whose default template argument changed is
  compared by the layout of its record, not as another field type.
- A stored snapshot compares equal to a fresh one where only optional facts of a
  function or class are absent.
