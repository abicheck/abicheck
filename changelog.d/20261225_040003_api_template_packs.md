### Fixed

- A function template parameter that became a pack (`T v` to `T... v`) is no longer an API break: a pack deduced from one argument takes every old call.
