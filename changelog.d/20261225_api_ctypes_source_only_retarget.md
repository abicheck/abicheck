### Fixed

- A function-pointer type that changes only in qualifiers behind a pointer, or
  in `noexcept`, is graded a source break wherever it appears: a typedef, a
  parameter, a result, a member or a variable. The call is made the same way,
  but a callback of the old type no longer converts. It was graded a binary
  break or, when only the callback's result gained `const`, a risk.
- A handle typedef that moves from one type clients never see defined to
  another (`typedef struct file *stream` to `struct pipe *`, a renamed opaque
  tag, or `void *`) is graded a source break. It stays a binary break when
  either type is defined in the header, or when the new library still uses the
  old one.
