### Fixed

- **An operator for another class is no `overload_added` risk.** Every `operator==` of a
  namespace shares one name; adding one is now a plain addition when no operand that reached
  the existing operator, or the built-in one, converts to the new operator's types. Bases,
  constructors, conversion functions and member templates count, and an unknown type
  keeps the risk.
