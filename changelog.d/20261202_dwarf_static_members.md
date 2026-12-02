### Fixed

- Exclude static data declarations from DWARF record layouts. This avoids spurious field removals when compiler versions encode the same declaration with different DWARF tags.
- Compare the object-relative position of DWARF bitfields. Equivalent DWARF 4 and 5 encodings now compare cleanly, and moves within a byte retain bit precision.
