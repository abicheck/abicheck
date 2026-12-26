### Fixed

- `using_declaration_removed` no longer reports a class with virtual functions
  whose name moved from one inline namespace to a new one that declares it alike.
- `overload_ambiguity_introduced` is an API break for a constructor too when every
  call ties. CastXML gives a constructor no symbol, so the types of its parameters
  were looked up in no class and stayed unproven.
- `inline_body_changed` records the qualified name of the function, also when its
  symbol is only the last part of that name.
- `layout_unverifiable` no longer names a template specialization that neither
  release instantiates while the new headers still define its template.
- A parameter spelled another way no longer hides that other parameters of the
  same function were reordered.
