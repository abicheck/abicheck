### Fixed

- Removing an `extern template` declaration is no longer an API break while the library still exports the instantiation and the header still declares its template. The export is also no longer called undeclared.
