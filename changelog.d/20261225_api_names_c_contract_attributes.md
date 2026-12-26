### Fixed

- **More contract attributes, and C headers** — `format`, `format_arg`,
  `malloc`, `alloc_size`, `alloc_align`, `assume_aligned`, `returns_twice` and
  `sentinel` are compared beside `warn_unused_result`, `noreturn`, `pure` and
  `const`, for C headers too and with both backends. A baseline from an older
  version is compared on the attributes it recorded.
