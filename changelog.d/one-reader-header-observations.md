### Changed

- A comparison of two libraries with separate headers no longer writes the header
  facts of each side to a file that nothing reads. It is a few percent faster on
  C++ libraries. Findings do not change.
