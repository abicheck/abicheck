### Fixed

- **Two classes with one name are not taken for one class.** A result narrowed
  from `p::B *` to a class derived from `q::B`, and a `p::T &` that became
  a `q::T *`, were graded compatible or as a source break. Both are now breaking.
  A covariant result over a base that is written with its namespace is now
  recognized with the Clang backend too.
