---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# A PDB found in a debug directory reaches no dump path

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-24): NARROWED.** This entry used to cover PDB, DWP and dSYM.
The DWARF artifacts are read now (`extract/dwarf_companion_files.py` for
`.dwp`/`.dwo`, `extract/macho_debug.named_dsym` for dSYM bundles).

`workflows/dump/pe.py` looks for a PDB through `pdb_utils.locate_pdb`: the path
recorded in the image, the image's own directory, then `debug.pdb_path`. The
directories given by `--debug-info` are not searched. A directory that holds
only the PDB therefore resolves nothing for a PE image, and the comparison
reports that it had no type evidence for that side (`UNCONFIRMED` when nothing
else changed).

Naming a PDB file directly in `--debug-info` is a usage error that points to
`debug.pdb_path`. Do not reject directories instead: they also hold ELF
sidecars.

To close it, pass the debug roots to `locate_pdb` as search directories and
match the PDB's GUID and age against the image's CodeView record.
