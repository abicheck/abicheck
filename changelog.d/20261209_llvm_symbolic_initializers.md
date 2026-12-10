### Fixed

- Compare LLVM bitcode symbolic initializers, including direct symbol
  references and nested constant expressions. References to local data with
  literal initializers retain their initial values across symbol renames.
