### Fixed

- A `static inline` function of a header that the library starts to export is
  again reported as no longer inline when CastXML reads the headers.
- A changed `noexcept` inside a member pointer parameter is reported again when
  the parameter and the changed type are both written through an alias.
- A field that a partial specialization lost is reported once with the Clang
  header backend, not once more from the class row.
- A template parameter added to a function template of a public header is an API
  break with the CastXML backend too; it was lowered to a risk.
