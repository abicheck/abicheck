### Added

- Compare standalone OpenCL SPIR-V modules for removed kernel entry points and targets and changes to known kernel argument ABI shapes.
- Report removed standalone SPIR-V function exports and changes to their known signatures, including signed and unsigned parameter extension.
- Compare explicit OpenCL SPIR-V sub-group widths and report increases in shared local memory size or named barrier count.
- Compare kernel arguments and execution requirements from fully readable legacy DPC++ images without host registration properties.
- Extract and compare standalone LLVM bitcode function and global object ABI with a compatible libLLVM.

### Fixed

- Detect changes to C++ deduction guide constraints and explicitness through the Clang and CastXML header frontends.
- Read complete legacy DPC++ sections containing aligned SPIR-V modules or a valid empty module.
- Batch C++ demangling for large release comparisons without expanding the process-wide cache.
- Preserve Itanium guard exports when filtering libmvec vector ABI symbols.
- Preserve ELF exports for standard-library templates instantiated over application types.
- Resolve pure virtual slots in their relocatable ELF sections without rereading symbol tables for each relocation section.
- Compare class-template partial specialization patterns containing type packs or fixed integer and boolean arguments whose parameter type is known, including patterns declared with a qualified namespace.
- Select SYCL host and device header contexts for Clang-spelled drivers whose job plans expose both frontends.
- Detect changes to members of unnamed C and C++ aggregates attached to named record fields.
