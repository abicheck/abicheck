### Fixed

- A reserved field put into use in a record built with `-fpack-struct` is
  `used_reserved_field` and no break when only debug information is available.
- A reserved field put into use in a record inside a namespace is reported once,
  not twice.
