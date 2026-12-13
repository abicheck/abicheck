### Fixed

- A SPIR-V import that both device images decorate with the same `BuiltIn` and
  value type, and that moved from `CrossWorkgroup` to `Input` storage (the
  oneAPI 2025 -> 2026 compiler change), is now the compatible
  `sycl_spirv_builtin_storage_class_changed` instead of a breaking
  `var_type_changed`. Embedded and standalone SPIR-V facts now record the
  `BuiltIn` decoration of each import (a pending extractor-generation change). Against a
  snapshot recorded before this change, which lacks that fact, the same move is
  `sycl_spirv_builtin_storage_class_unverified` (risk), with the missing fact
  named in the report. Undecorated imports, a changed `BuiltIn`, a changed
  value type and any other storage move stay `var_type_changed`.
