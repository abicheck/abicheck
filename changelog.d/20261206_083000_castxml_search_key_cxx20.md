### Fixed

- The shared unparseable-header search no longer treats a header whose only
  C++ signal is C++20 syntax as settling its own language: another header
  can cancel that signal (`typedef int constinit;`), so exports naming such
  a header's identifiers now separate the search keys of libraries that
  differ there.
- A mangled export with a digit run longer than Python's `int()` limit no
  longer raises while the search key is built.
