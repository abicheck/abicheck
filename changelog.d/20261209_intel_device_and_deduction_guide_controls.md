### Added

- Compare standalone OpenCL SPIR-V modules for removed kernel entry points and targets and changes to known kernel argument ABI shapes.
- Report removed standalone SPIR-V function exports and changes to their known signatures, including signed and unsigned parameter extension.
- Read explicit sub-group widths, shared local memory sizes and named barrier counts from OpenCL SPIR-V. Report a changed subgroup requirement when both images expose it.

### Fixed

- Detect changes to C++ deduction guide constraints and explicitness through the Clang and CastXML header frontends.
- Read complete legacy DPC++ sections containing aligned SPIR-V modules or a valid empty module.
- Batch C++ demangling for large release comparisons without expanding the process-wide cache.
- Preserve Itanium guard exports when filtering libmvec vector ABI symbols.
- Preserve ELF exports for standard-library templates instantiated over application types.
- Resolve pure virtual slots in their relocatable ELF sections without rereading symbol tables for each relocation section.
