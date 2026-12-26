---
doc_type: migration
audience:
  - library-maintainer
  - ci-owner
level: intermediate
lifecycle: migration
generated: false
---

# Upgrading from 0.8 to 0.9

Pin the scanner and the GitHub Action to the same release. The pip install
includes CastXML 0.8.0 on supported platforms. Teams upgrading from 0.7
should also apply the [0.8 CLI and configuration renames](upgrading-to-0.8.md).

## Replay a representative comparison

```bash
abicheck compare old/libfoo.so new/libfoo.so \
  --header old=old/include/foo.h --header new=new/include/foo.h \
  -o json=compare-0.9.json
```

Supply the public headers from each build. Header analysis now detects
withdrawn overloads and default arguments and distinguishes more changes to
by-value C++ arguments and returns. When a dependency enum changes, review
how its value reaches the public ABI before adjusting a gate. A DWARF record
with only a declaration can also qualify the reported assurance. See
[Understand your first report](first-report.md).

## Check automation that consumes reports

- For a removed ELF export, inspect the exact symbol variant, version and
  binding before attributing the loss to a shipped client. In a consumer
  manifest, set `artifact_role` to `released_client` for a shipped binary.
  A PIC relocatable object marked `control_object` can instead be linked
  against each provider when both library files and the linker are available.
- For two deployment directories, repeat `--used-by` to inspect more than one
  unchanged ELF client. The release report records the modeled bindings for
  each client. See [Check an old ELF client](../use/multi-binary.md#check-an-old-elf-client-in-both-release-directories).
- Explicit CastXML source replay now collects public C macros using its
  own preprocessor if the XML producer lacks native macro support. Re-dump
  both sides to compare the same extraction recipe. The C replay cache
  version changes. A failed pass cannot establish macro removal.
- When both ELF libraries expose the same public C variadic function,
  `analysis_assurance.notes` explains the limits of the ellipsis. Test
  old callers for each format or selector. This note alone changes
  neither the verdict nor the exit code. A `va_list` parameter gets the
  same note.
- Public macro constants of every spelling are compared at header depth:
  negative and large integers, suffixes, expressions such as `(1 << 2)`,
  strings, floating literals, lowercase names and function-like macros. A
  changed value or a removed macro gives `public_macro_value_changed` or
  `public_macro_removed` (`API_BREAK`, exit 2). Previously most of these gave
  `NO_CHANGE` (exit 0). This includes version macros, so a release that only
  changes `LIB_VERSION` now reports it; suppress that symbol if clients do not
  depend on its value. `analysis_assurance.notes` names a macro that could not
  be compared. That note changes neither the verdict nor the exit code.
- A header that the `-H` file includes is no longer private only because it is
  not listed. A break of an export that it declares now gives exit 4, with or
  without `--include`. To keep a boundary, pass a header directory or set
  `scope.public_header_dirs`. A path such as `detail/` or `*_impl.h` also
  marks a header as private.
- A new public macro that replaces an enumerator by another integer, such as
  `#define OPT_A 5` next to `enum { OPT_A = 1 }`, now gives
  `public_macro_value_changed` (`API_BREAK`, exit 2). Previously it gave
  `NO_CHANGE` (exit 0). Both sides must have a macro inventory from the same
  frontend, for a single public header with the same file name or for several
  headers, and the same predefined macros and `-D` options. Otherwise `analysis_assurance.notes` says that
  the values were not compared.
- A declaration respelled to the same type, such as `void *` to `handle_t`,
  `struct s *` to `s_t *`, `uint8_t *` to `unsigned char *` or `L` to `n::L`,
  now gives no type change (exit 0). Previously it could give a breaking type
  change (exit 4). A typedef that carries `aligned` or another layout attribute
  keeps the break, because the header frontends do not record the attribute.
  A stored snapshot from an earlier version does not record which type a
  spelling names: compared with one, the C cases give
  `abi_equivalent_type_changed` or a break. Dump the baseline again to avoid
  this.
- Two types that share one spelling are now reported. A result `T` that named
  `A::T` (`int`) and now names `B::T` (`double`) gives `func_return_changed`
  (exit 4), where the CastXML frontend gave `NO_CHANGE`.
- For public C exports that keep a `void *` parameter at the same position,
  `analysis_assurance.notes` now identifies the unverified payload layout.
  This includes unambiguous typedefs. An opaque handle alone gives no
  evidence of a break. For a tagged buffer, exercise the old binary with
  each supported tag. The note leaves the exit code unchanged.
- On Linux x86-64, some C signature edits now return `API_BREAK` (exit 2)
  when headers and the SysV model establish that the original binary
  call still works. Previously they returned `BREAKING` (exit 4).
  For example, removing an unused trailing integer preserves the other
  registers. Inserting an argument, shifting a surviving argument or
  introducing a hidden return buffer can still break old binaries.
  The JSON `call_axis_shadow` entry explains the call classification.
  Check the report's exit decision, including any independent breaks.
- On Linux x86-64, a type behind a pointer or reference, in an array or in a
  callback can now change its name with exit 2 instead of 4, when old binaries
  read it alike. Examples are `long *` to `long long *` and `char[8]` to
  `signed char[8]`. When neither headers nor sources show the declaration,
  the default policy reports a risk (exit 0). An override in the policy file
  and the other findings of the run still count. A sign change, such as `long *` to `unsigned long *`, is
  still a break.

A CI job that previously stopped only on exit 4 should also handle exit 2
if it promises source compatibility. To keep the older gate for signature
changes, set `func_params_changed` and `func_return_changed` to `break` in
the policy file's `overrides` block. Rebuild old clients to check their
actual usage, including assignments to a typed function pointer.

The [CLI reference](../reference/cli-reference.md),
[Action inputs](../reference/github-action-inputs.md),
[configuration keys](../reference/config-keys-reference.md) and
[Python API reference](../reference/python-api-reference.md) document
the current interfaces.
