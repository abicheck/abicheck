### Fixed

- Fields of an anonymous struct inside another anonymous member are read from DWARF.
  Grouping `int x; int y;` as `union { struct { int x; int y; }; int v[2]; }` is no
  longer reported as two removed fields.
