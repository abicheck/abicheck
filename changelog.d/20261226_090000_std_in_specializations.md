### Fixed

- An edit of one partial specialization no longer hides the edit of another whose
  arguments differ only by `std::`, such as `Box<T, std::X>` and `Box<T, X>`.
- An `inline` variable is recognised below a comment that holds a form feed or a
  Unicode line separator.
