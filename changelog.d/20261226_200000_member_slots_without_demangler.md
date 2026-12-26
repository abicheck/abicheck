### Fixed

- A dump that reads debug information records the same class members with and without a demangler installed. Without one, the results of inline members and the classes whose code only the library holds were missing.
