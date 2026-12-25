### Fixed

- `type_became_opaque` is now an API break instead of an ABI break. A header
  that stops defining a type breaks source that needs the definition. A built
  consumer keeps the size and offsets it compiled in, so it breaks only if the
  library changed them at the same time. That is still an ABI break where debug
  information on both sides shows it. Otherwise `layout_unverifiable` is
  reported beside it, also for the values of an enum. A union hidden this way no longer also reports `union_field_removed`.
- An enum the header only declares (`enum class E : int;`) is reported once as
  `type_became_opaque`. It was reported as one `enum_member_removed` ABI break
  per enumerator.
