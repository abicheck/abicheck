### Fixed

- Allow CastXML to parse GCC 16's libstdc++ in pre-C++23 mode when GCC emulation exposes an unsupported explicit-object extension.
- Avoid assigning a bare source name to GCC 16's unnamed inline dependency instantiations when CastXML omits their ABI symbol.
