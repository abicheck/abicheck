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
  (`COMPATIBLE`). The release number of the library (`LIB_VERSION`,
  `LIB_VERSION_MAJOR`) reads the new kind `public_macro_version_changed`
  (`COMPATIBLE`), while an ABI, API or protocol number stays a value change.
  Export decorations are not compared here; a macro that gives declarations
  another calling convention is a value change. Create new snapshots on both
  sides to use this.
- **Source replay judges a macro as the header comparison does.** It compared
  the replacement text, so `4` to `(2 + 2)` read `API_BREAK` with `--sources` and
  no change without. A macro whose name became a function, a constant or an
  enumerator reads `public_macro_expansion_changed`, not `public_macro_removed`.
