### Fixed

- A class, enumeration or function that moved to another namespace and left a
  using-declaration or alias behind is read as kept only when the new
  declaration serves every caller of the old one. A changed result, a lost
  default argument, a deleted or explicit member, narrowed access, a withdrawn
  friend or an unscoped enumerator that was not re-exported is a source break
  again. A parameter or field whose class only moved is no longer an ABI break.
