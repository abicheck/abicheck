### Fixed

- **A constructor parameter respelled through a typedef is no longer a break.** CastXML
  names no constructor's symbol, so `Timer(int)` becoming `Timer(Ms)` with `typedef int Ms`
  read as a removal, an addition and `overload_set_rerouted`. The two are now matched
  through each side's typedefs. `overload_set_rerouted` also no longer counts a member
  matched on both sides, nor a constructor the compiler generates.
