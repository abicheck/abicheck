### Fixed

- Compiler-family detection reads only the compiler banner of `DW_AT_producer`
  and `.comment`, never an option value: a GCC unit built with
  `-fprofile-dir=/tmp/icc` was identified as ICC with no version, which made
  the knowledge pack treat GCC rules as out of scope for it.
