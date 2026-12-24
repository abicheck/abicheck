### Fixed

- **`debug: {format: ctf}` reads what `gcc -gctf` writes.** The CTF reader
  accepted only the illumos format, so the `.ctf` section of a GCC-built
  library was rejected, reported as `no .ctf section`, and the comparison went
  on without type layouts. GNU CTF is now read in full: single dictionaries and
  the linker's archives, compressed or not, with one definition per unit kept
  when they conflict. A `.ctf` or `.BTF` section that was asked for and is
  there but cannot be read is now an error, like unreadable DWARF, instead of
  being called absent.
