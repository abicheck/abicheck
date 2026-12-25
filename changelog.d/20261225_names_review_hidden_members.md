### Fixed

- A derived class that redeclares a base function with another result, deleted, not
  static or without its default arguments is a source break and not a risk. A
  using-declaration that adds the overloads of a second base is reported.
