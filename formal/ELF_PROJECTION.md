# From an ELF file to a frozen field read

[ElfProjection.file_to_model](lean/AbiLean/ElfProjection.lean) starts with
`inspect file = some r` on **the entire byte list**. It gives evidence for
the mapped file, the concrete call, its return, the exit status, and the
result of the [SysV consumer](lean/AbiLean/SysvAccessProjection.lean).
Acceptance is decidable. Rejection leaves the file outside this profile.

## What is checked

* [ElfLoad](lean/AbiLean/ElfLoad.lean) parses little-endian ELF64 for the
  System V x86-64 profile. `load_iff` characterizes the supported headers.
  An aligned low-half ET_EXEC has one page or less of file data, one RX
  PT_LOAD at file offset zero, equal file and memory sizes, no sections
  and no interpreter. The entry follows the headers. `mapped_byte` proves
  every requested byte came from the corresponding file position.
* [ElfCall](lean/AbiLean/ElfCall.lean) decodes a RIP-relative LEA into
  RDI, direct CALL, an unsigned 32-bit load from RDI or RDI+disp8, RET,
  MOV EDI,EAX, MOV EAX,60 and SYSCALL. Only nonnegative displacements are
  supported. All fetches and reads stay within the declared segment.
  `recognize_iff` gives the exact local checks for an aligned eight-byte
  record and this call shape.
* `execute` proves the two-, four- and seven-step states from those local
  checks for arbitrary initial DI and AX. A one-word stack represents the
  pushed continuation. RET restores the caller PC and stack depth.
  `stack_discipline` gives the callee alignment and separation for every
  initial pointer meeting the stack precondition.
* [ElfReader.encoding](lean/AbiLean/ElfReader.lean) reconstructs the
  contiguous instruction encoding from individual fetches. `mapped_read`
  proves that the load at the effective address equals the field read in
  the extracted record. The recognizer never compares the result with a
  model verdict. `file_to_model` derives that equality.
* [ElfWitness](lean/AbiLean/ElfWitness.lean) reduces five complete files
  with the kernel. `frozen` establishes the unchanged reader in the mixed
  release and the unchanged data on recompilation. `tag_regression`
  identifies the representation mismatch and raw offset rule using a
  contract that promises tag 7. The displacement moves from 0 to 32 bits.
  `unsupported` checks fourteen mutations or truncations.

## Native cross-check

[The generator](experiments/elf_projection.py) compiles separate reader and
data definitions with GCC and G++. It packs each pair with a short entry
stub in a 160-byte static image. Linux runs all ten files. The two languages
must yield identical bytes. The GCC job compares the generated Lean literals
against the ones checked during the Lean build. No compiled binaries are
required in the repository.

| File | Reader offset | Words | Modeled EAX after RET | Native exit |
|---|---:|---|---:|---:|
| old | 0 | 7, 11 | 7 | 7 |
| mixed | 0 | 11, 7 | 11 | 11 |
| rebuilt | 4 | 11, 7 | 7 | 7 |
| control | 0 | 7, 19 | 7 | 7 |
| wide | 0 | 263, 11 | 263 | 7 |

Use Linux x86-64, GCC, G++, GNU objcopy, Python 3.11+ and Lean 4.15.0.
Run from the repository root with a fresh executable temporary directory.

```sh
out=$(mktemp -d)
python -m formal.experiments.elf_projection --out "$out/images" --lean "$out/ElfImages.lean"
diff -u formal/lean/AbiLean/ElfImages.lean "$out/ElfImages.lean"
cd formal/lean
lake build AbiLean.ElfWitness
lake env lean --run ElfInspect.lean "$out/images/c17/"*.elf "$out/images/c++17/"*.elf
```

[ElfInspect](lean/ElfInspect.lean) also accepts other files. A name in its
output means byte-for-byte equality to that fixture. An accepted unlisted
file has a computed reading only. The I/O path and the command's execution
are trusted. The named proofs are checked against the literal byte lists.

## What the proof does not settle

* The CLI, compiler, section extraction and packing connect source names
  and the on-disk file to the experiment. The mathematical result on the
  literals is independent of their provenance. No proof establishes the
  compiler's translation of arbitrary source or the identity of a field
  in debug info.
* The loader models the segment contents after successful admission.
  Linux policy, available mappings, page padding and startup are external.
  There is no dynamic linking, relocation, symbol interposition or PIE here.
* The instruction rules are a small operational specification. Hardware
  agreement, a valid writable stack slot, normal syscall completion and
  absence of races, signals or faults are platform assumptions. Initial
  register independence is limited to the registers the model represents.
  The native test observes the low eight bits only. The wide case
  demonstrates the loss of information.
* The [earlier DSO and source experiments](SYSV_PROJECTION.md) are separate.
  This proof does not certify the general loader, the full ABI catalog,
  every C/C++ program, or the Python analyzer's final policy decision.
