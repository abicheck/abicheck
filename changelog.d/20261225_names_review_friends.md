### Fixed

- A hidden friend that lost its body and has no export, or that went to another
  class, is a source break, and so is a function whose only declaration left is
  the friend's. A withdrawn `friend class` is no longer silent when the class is
  only declared, belongs to a class template, or merely appears in an exported
  parameter. Friend function templates are recorded by CastXML dumps too.
