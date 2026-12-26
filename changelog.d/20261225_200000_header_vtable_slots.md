### Fixed

- A comparison with headers names each virtual method whose vtable slot moved,
  when the libraries carry DWARF. If a change to a base class moved the slot,
  only the class was reported. Two bases that trade places are still reported on
  the class that inherits them. Overrides declared in another order at the same
  slots are no longer reported as `type_vtable_changed`.
