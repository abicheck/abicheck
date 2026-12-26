### Fixed

- A Clang library built with `-fpack-struct` no longer reports false alignment
  changes when the option is given to the dump. Clang does not record the option
  in debug information, so natural alignment was assumed.
- `handle_type_changed` is no longer reported when a header starts including
  another class with a typedef of the same name, such as `std::string::pointer`.
