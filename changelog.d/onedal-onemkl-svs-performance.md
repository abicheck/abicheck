### Performance

- Comparing oneMKL release directories is three times faster and needs less than half the
  memory: the header surface the members share is read back much faster.
- Comparing Intel SVS headers finishes. It ended in a recursion error, because a
  class template there inherits from another instance of itself.
- C++ headers named `.h` are read once for the declarations and the header graph;
  on oneDAL the second reading took 12 seconds a side.
- Large clang ASTs are released once nothing reads them any more, and constructor
  matching indexes each side once per comparison.
- A header that cannot be parsed for a missing include is recognized by the
  preprocessor, without a full compiler run.
- Inside a container, file cache no longer counts as used memory when abicheck
  decides whether two sides fit in memory together.

### Fixed

- Clang scans of GCC-built C++ libraries see the sized `operator delete` overloads
  that GCC declares by default since C++14.
