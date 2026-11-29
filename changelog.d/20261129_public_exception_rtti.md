### Fixed

- On Linux x86-64, detect when a shared library makes the sole public base of an exported exception type private. A frozen client can then select a different exception handler even though the throwing function keeps its signature.
