### Fixed

- A template specialization that the headers only name through a pointer
  (`Box<int> *`) is no longer reported as `type_became_opaque`, or as gaining
  fields and constructors, when one version cannot instantiate it, for example
  because its argument type lost its definition. No layout exists for it on that
  side, so the report says `layout_unverifiable`. It is
  still `type_became_opaque` when the template lost its definition, now also
  when neither version instantiated it.
- A member that moves between anonymous structs or unions, or whose anonymous
  struct becomes a union, is reported as `anon_field_changed`. It was reported
  as `type_field_type_changed`, although its type is the same.
- An unallocated common symbol that gold marks only by its section index is read
  as a common symbol, so `common_symbol_risk` is reported for it.
