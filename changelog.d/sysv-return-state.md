### Added

- **SysV x86-64 return-state checks.** Binary comparison detects regressions in RBX, stack restoration, MXCSR control bits, the x87 control word and the direction flag for supported straight-line ELF exports. It reports `sysv_return_state_violated` when the release preserves the modeled state and the replacement demonstrably violates it.
