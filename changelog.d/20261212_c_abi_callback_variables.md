### Fixed

- L2 CastXML scans now retain a non-default calling convention on exported
  callback variables, including C-linkage declarations. A change to their
  function-pointer ABI now produces a variable type finding.
- When both L2 scan profiles establish the Linux AMD64 default convention,
  explicit `sysv_abi` on a callback variable compares equal to the implicit
  convention.
- ABI Forge can replay C clients against stripped C, C++, and Go libraries
  and verify the L2 findings on live and stored comparisons.
