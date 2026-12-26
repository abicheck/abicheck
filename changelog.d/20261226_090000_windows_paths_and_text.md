### Fixed

- **`deps --root` on a Windows host looks inside the root** — `--search-path`,
  `--ld-library-path` and the default directories of a target, such as
  `/opt/lib`, were looked up on the host's own drive instead, so a directory
  that exists only in the image was refused and its libraries were not found.
- **Reports and generated sources are read and written as UTF-8 on every
  host** — `aggregate` read a report in the Windows code page, which garbled or
  refused one with a non-ASCII name.
- An edit of a partial specialization with a constant parameter or a parameter
  pack, such as `Box<T, N>` or `Node<T, Rest...>`, is reported once. It was
  reported as two findings under two spellings.
- A binary-only dump records the same facts with and without a C++ demangler
  installed. Without one it left out what debug info says about the members of
  the exported classes, so a comparison could miss a removed inline function.
