### Fixed

- Removing an `extern template` declaration is no longer an API break while the library still exports the instantiation and the header provably gives the class the same layout. The header rows compare everything that decides it: bases, members, alignment, packing, bit-field widths, virtual functions, and the constants, macros, types and specializations they use. Without that proof the removal stays reported. The export is also no longer called undeclared.
- A class template no instance measures reports changed alignment or packing (`type_alignment_changed`), bit-field widths (`field_bitfield_changed`), virtual functions and bases (`type_vtable_changed`), and reordered members (`type_field_offset_changed`).
- Headers read as several translation units keep their template rows when one unit only declares what another one defines.
