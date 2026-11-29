### Fixed

- On Linux x86-64, detect when a shared library makes the sole public base of an exported exception type private. A frozen client can then select a different exception handler even though the throwing function keeps its signature.
- Keep the class owning a public pointer-to-member parameter reachable during ABI comparison. This preserves base-layout diagnostics when a frozen converted member pointer refers to the wrong receiver.
- Identify a libstdc++ dual-ABI flip from native ELF function exports when a stripped library's public headers expose only the compiler-default spelling.
- Report removal of a header-spelled function template specialization on Clang versions that omit the explicit-specialization marker from the text AST.
