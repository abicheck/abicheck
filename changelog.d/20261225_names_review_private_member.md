### Fixed

- The implicit members of a private nested class are compared by CastXML dumps when a
  public member hands an object of that class to the caller. A member class that
  stops being public is a source break with the clang backend as well.
