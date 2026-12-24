### Fixed

- **DWARF verifies a sibling's import** — a release `compare` of libraries
  built with `-g` reported `bundle_intra_dep_signature_unverified` ("neither
  side has real DWARF/header type evidence") for every function a sibling
  imports, because only the header-derived calling convention counted. The
  convention DWARF records now counts too. The finding remains for a library
  without debug information and headers, and when one side has only DWARF and
  the other only headers, where its text now says the two sides share no
  source.
