### Fixed

- Detect moved direct C++ bases on Linux x86-64 when an exported function returns a pointer to the class and its layout comes from a header on one side and DWARF on the other.
- Report a parameter change instead of lost visibility when a virtual member of a class template has a uniquely identified replacement with a different signature.
