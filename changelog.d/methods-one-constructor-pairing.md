### Changed

- **One rule pairs a constructor whose parameter is written through an alias.** Two
  passes did it with different proofs. The remaining one reads each parameter in
  the class's scope on its own side, covers constructors of class templates, and
  pairs before the other properties are compared.
