### Fixed

- **An operator for another class is no `overload_added` risk.** Every `operator==` of a
  namespace shares one name; adding one for a class the existing operator does not take
  is now a plain addition.
