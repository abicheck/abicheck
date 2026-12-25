### Fixed

- Giving an anonymous union or struct member a name, or taking the name away,
  is reported as `field_renamed` (`n` -> `u.n`) when every member provably keeps its
  type and offset. That is a source break. It was reported as members removed,
  a binary break. The same holds for members that move into, or out of, a named
  record at the same place. A member of an unnamed struct whose offset is not
  certain, because padding leaves room for an alignment attribute, stays removed.
