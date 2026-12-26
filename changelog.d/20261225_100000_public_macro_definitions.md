### Fixed

- **Every form of a public macro is compared from the header.** Only plain
  integers were read before. The CastXML and Clang frontends now record each
  definition of a single public header, and the comparison expands and
  evaluates it. `#define F (1 << 2)` to `(1 << 3)`, `"a"` to `"b"` and `1.5` to
  `2.5` read `public_macro_value_changed` (`API_BREAK`, exit 2), and so does a
  function-like macro whose old calls no longer fit. `4` to `(2 + 2)`, or a
  renamed macro parameter, is no change. A removed macro of any form reads
  `public_macro_removed`. A type, a body or a form that changed without proof
  that old uses fail reads the new kind `public_macro_expansion_changed`
  (`COMPATIBLE_WITH_RISK`). A new macro reads the new kind `public_macro_added`
  (`COMPATIBLE`). The release number of the library reads
  the new kind `public_macro_version_changed` (`COMPATIBLE`) when the macros of
  its stem state a release in both headers (`LIB_VERSION_MAJOR`, `_MINOR` and
  `_PATCH`, or `LIB_VERSION "1.2.3"`) and the new one is later. The version of a
  format, a protocol or an ABI stays a value change. Export decorations are not
  compared; a macro that gives declarations another calling convention is a value
  change, and one that packs, aligns or inlines what a client declares is an
  expansion change.
- **A public macro is compared through the macros it names.** A change of a
  reserved macro or of one in an included header reports the public macros that
  expand through it. Lost parentheses (`(1 + 2)` to `1 + 2`), `long` against
  `long long`, `char` against `signed char`, `0.0` against `-0.0`, and an empty
  feature macro that was removed are reported too.
- **A new macro that replaces a declared name is no plain addition.** It is
  reported when it hides a function, member, enumerator, type or namespace of
  the old headers. Create new snapshots on both
  sides to use this.
- **Source replay judges a macro as the header comparison does.** It compared
  the replacement text, so `4` to `(2 + 2)` read `API_BREAK` with `--sources` and
  no change without. A macro whose name became a function, a constant or an
  enumerator reads `public_macro_expansion_changed`, not `public_macro_removed`.
