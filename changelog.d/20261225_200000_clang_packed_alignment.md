### Fixed

- A Clang library built with `-fpack-struct` no longer reports or hides record
  alignment changes by mistake when the option is given to the dump. Clang does
  not record the option in debug information, so natural alignment was assumed.
