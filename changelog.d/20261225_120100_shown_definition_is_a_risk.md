### Fixed

- `opaque_invariant_broken` is now a risk instead of an ABI break: a header
  that starts to define an opaque type breaks no existing consumer, which holds
  only pointers. The members, bases and virtual functions of such a class are
  no longer compared with the empty old declaration. A function that starts to
  pass the type by value is still an ABI break of its own.
