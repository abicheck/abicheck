### Changed

- Scans with C++ headers run the compiler fewer times: a header that only says
  "do not include", a template that is only declared, and the compiler's own
  intrinsics no longer cost an extra parse of every header.

### Fixed

- A compiler warning about one class template specialization no longer leaves
  it without a layout when another specialization in the same headers cannot be
  completed. Snapshots of such libraries hold more types than before.
