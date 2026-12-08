---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# GCC aggregate debug filtering hides field-offset changes

The AbiForge fixture builds GCC C++ providers with twelve exposed
records and swaps two same-sized fields of each. The old client
passes six records by value and reads six returned pointers. Both
routes observe the reordered offsets. The provider retains the same
accessor exports and record sizes.

Default DWARF 5 contains full layout DIEs. The public binary comparison
returns `BREAKING` and reports both field offsets for all twelve records.
With `-femit-struct-debug-detailed=none`, GCC keeps the declaration
DIEs and omits the layouts. For the same source and offset changes,
the public comparison returns `NO_CHANGE`. With
`-femit-struct-debug-baseonly`, it reports the changes in companion-header
records while the other changed offsets disappear from the findings.

Reproduce the public comparisons and the rejected-options control with
`python -m abiforge.run.compiler_struct_debug /tmp/struct-debug.json --compact`.
The receipt pairs the public verdicts with the client results and the
observed ELF type evidence.

Index: [Known gaps](../known-gaps.md)
