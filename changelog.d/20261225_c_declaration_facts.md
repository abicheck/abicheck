### Fixed

- **C declaration facts read the same with CastXML, Clang and DWARF.**
  - An `asm("...")` label on a C declaration names its symbol in every lane. A
    redirect that keeps the old symbol is compatible, and one that drops it is a
    removal. The new kind `symbol_rebound` reports a kept symbol that now belongs
    to another declaration.
  - `noreturn`, `const`, `pure` and `unavailable` (or `error`) on a function are
    compared in both header lanes, whatever their spelling. A function that
    becomes `unavailable` is a source break; losing that attribute is compatible.
  - With Clang, an `aligned` attribute added to or removed from an array, pointer
    or record variable reports `var_alignment_changed`, as with CastXML.
  - A trailing `T data[0]` and `T data[]` are one flexible array member, in C++
    too.
  - A changed signature published as a new default symbol version is a source
    break, not an ABI break, when the library keeps the old version as a separate
    function. The report no longer recommends a new SONAME for it.
  - Dump stored baselines again to compare these facts.
