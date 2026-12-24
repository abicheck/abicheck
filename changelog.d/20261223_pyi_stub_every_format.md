### Fixed

- The `.pyi` stub beside a Windows or macOS extension module is read again when
  the dump has no headers. Such a dump did not record its file's path, so the
  stub was never looked for: `compare` reported a removed internal helper as an
  ABI break and missed a changed public Python signature.
