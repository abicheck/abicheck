### Fixed

- Skip template-instantiation replacement indexing when a comparison has no
  applicable public export removal or surviving public export. This avoids
  scanning large binary-only symbol tables for findings that require public
  declaration evidence.
- Skip SYCL overload reconciliation when the baseline has no function
  parameter evidence.
- Retain a comparison's batch-demangled names through finding disposition so
  large C++ export inventories do not restart the demangler for each name.
- Index default-template-argument candidates by callable, argument count,
  and leading argument. Parse each candidate's arguments once per comparison.
