### Fixed

- Fix a native GCC plugin crash when public C++ headers include `<istream>` by skipping friend declarations of dependent class types during the final namespace walk.
