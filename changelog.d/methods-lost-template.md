### Fixed

- **CastXML reports a function template that becomes an ordinary function.** A
  client that writes `o.same<int>(3)` no longer compiles, but a new ordinary
  function with the same name hid the lost template. It is now
  `inline_function_removed` with both header backends.
