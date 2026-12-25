### Fixed

- **Public nested types belong to their class's surface** — a public member
  class that no function signature mentions is compared on the Clang backend,
  so removing it is a source break as it is with CastXML. The implicit members
  of a private nested class no longer put that class into the public surface
  on the CastXML backend.
