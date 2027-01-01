# A frozen client and a replaceable data library

The same Linux x86-64 SysV LP64 executable calls two existing functions.
Only their transitive data dependency changes. For the supported files,
Lean proves which requests bind, which bytes the first function reads
and what happens at both returns. All addresses below are relative to the
owning DSO unless stated otherwise.

For zero-filled data, unaligned reads and permissions that change after
binding, see the [four-page extension](PAGE_ACCESS.md).
[PageRefinement](lean/AbiLean/PageRefinement.lean) relates the two
profiles on the original inputs under normal permissions.

## What counts as a break

Start from an installation returning a specified pair. Choose what the
client is entitled to observe before comparing deployments.

| Contract | Necessary and sufficient evidence of loss in this profile |
| --- | --- |
| All mandatory requests bind | An unavailable dependency, failed version admission or unresolved symbol |
| Preserve both 32-bit returns | A binding failure or the **first** differing byte of the selected word, at index 0, 1, 2 or 3 in increasing address order |
| Preserve successful process exit, distinguishing the same loader failures | A binding failure or a change in the low four bits of the first return |
| Rebuild unchanged C or C++ source | Outside this binary experiment |

[DataContract.binary_loss, loss and unique](lean/AbiLean/DataContract.lean)
prove both directions for the first two contracts.
[DataExit.loss](lean/AbiLean/DataExit.lean) derives the third directly
from the low nibble in each mapped file. The original must work
and the replacement must lie in the declared domain. A missing file is a
modeled outcome. An unrecognized ELF shape produces no verdict.
[DataRealized.lean](lean/DataRealized.lean) proves that one host requires
all seven labels **with these witness meanings**. The four indices locate
a discrepancy in the selected operand. A change to the pointer, relocation
or underlying object can cause that discrepancy. The index alone does
not identify which file edit caused it.

### How many observations can occur

The second function always reads the same word of the executable. The first
can return any unsigned 32-bit word. The client computes
`((16 * first + second) mod 2^32) mod 256`. For a fixed second word the
successful exits therefore have exactly 16 possible residues. The three
loader errors are distinct observations in both columns.

| View | Upper bound for every fixed admitted host | Minimum candidates covering the pinned host |
| --- | ---: | ---: |
| Failure with its fixed payload, or both returns | 4,294,967,299 | 4,294,967,299 |
| Failure with its fixed payload, or the exit byte | 19 | 19 |

[DataBound](lean/AbiLean/DataBound.lean) proves the bounds and the
exit congruence. [DataCover](lean/AbiLean/DataCover.lean) proves the
existence of representatives for any family of supported installations,
possibly infinite. Each choice is one installation for both calls. The
cover preserves and reflects the set of possible observations. The choice
proof supplies no procedure for searching an arbitrary family.

The lower bounds in [DataSharp.lean](lean/DataSharp.lean) use the GNU ld
file embedded in [DataWitness.lean](lean/DataWitness.lean). Lean checks
that all loading metadata and the six table reads used here end by file
offset 4096 and the four-byte operand starts there. [DataEdit.every_word](lean/AbiLean/DataEdit.lean)
constructs an ELF replacement for **every** word by changing just that
range. The file length, all other bytes, mappings, binding and second
return are preserved. Three other candidates realize the failures.
These are minimum sizes for preserving all observations in these views.
A single yes/no policy can identify many of the observations.

## From ELF bytes to registers

The host consists of one ET_EXEC and two versioned function providers.
The client needs both providers. The first provider needs the data DSO,
which exports an eight-byte STT_OBJECT named `slot` in the example.
The second provider reads the executable's immutable record.

| Stage | Checked statement |
| --- | --- |
| Admission | [DataParse](lean/AbiLean/DataParse.lean) proves both parser directions and existence of the two file-backed reads. [DataAgreement.domain_iff and inspect_iff](lean/AbiLean/DataAgreement.lean) characterize supported inputs and events independently of the executable inspector. |
| Graph | [DataLink](lean/AbiLean/DataLink.lean) derives dependency order, version obligations, matching definitions and exact eager writes. The graph's reachability and first-provider relations specify the failures. |
| Relocations | [DataTables](lean/AbiLean/DataTables.lean) checks the object import, version indices, relocation kinds, sizes and addends. [DataRun.install_iff](lean/AbiLean/DataRun.lean) derives the four physical writes from the lookup plan and the RELA bytes. |
| Memory | [DataPlacement](lean/AbiLean/DataPlacement.lean) separates the writes and proves the reads in one byte map. [DataExecution](lean/AbiLean/DataExecution.lean) proves that instruction bytes survive and that every permutation yields the same final memory. |
| CPU | [DataCPU](lean/AbiLean/DataCPU.lean) places the PIC loads, calls and returns. [DataRun.all_orders and runs_iff](lean/AbiLean/DataRun.lean) equate inspection with the observed registers after the second return and the exit for every permitted placement. An explicit placement proves existence. |
| Local evidence | [DataBytes.First.raw](lean/AbiLean/DataBytes.lean) recovers initialized bytes at the two file offsets, including the equal prefix. The selected offsets may differ between releases. |

In the pinned image the loader writes the data owner's base plus 8192
to its slot at offset 8200 using R_X86_64_RELATIVE. R_X86_64_GLOB_DAT
writes the address of that slot into the first provider's GOT at offset
8184. Two R_X86_64_JUMP_SLOT writes bind the client's PLT entries. The
first function loads the GOT word, dereferences the slot, then reads four
bytes into EAX. The model reaches the first return at step 7, the second
at 13 and exit at 18. The second word is 11.

## Tests that separate the contracts

The pinned baseline returns 7 and 11 and exits with 123. Offsets in this
table are zero-based positions in the data **file**. The single-byte
differences are proved over whole ELF literals.

| Replacement | Change from baseline | First return | Exit |
| --- | --- | ---: | ---: |
| initialOnly | Change only the stored pointer at 4104 | 7 | 123 |
| addendOnly | Change only the explicit RELA addend at 552 | 11 | 187 |
| changedPointer | Change both to select the next cell | 11 | 187 |
| sameValue | Select the next cell and give it value 7 | 7 | 123 |
| unusedCell | Change only the unselected cell at 4100 | 7 | 123 |
| changedPointee | Change the first byte at 4096 | 13 | 219 |
| collision | Change only 4097 | 263 | 123 |
| byteTwo | Change only 4098 | 65,543 | 123 |
| byteThree | Change only 4099 | 16,777,223 | 123 |
| highWord | Change three high bytes to form 0xFEDCBA07 | 4,275,878,407 | 123 |

The two mismatched pointer controls are deliberate file edits after
linking. The loader overwrites the destination with base plus explicit
addend. The Linux replay also exercises absence, a missing symbol and
a missing version. The original executable supplies the real exit byte.
A separate fixed probe records both full words. The replay checks the
bindings of both programs against each other. The values recorded by
the probe are independent native evidence, with no claim to have traced
every register of the original executable.

## Reproduce

Run from the repository root with Lean 4.15.0 and Lake.

```sh
bash formal/experiments/data_kernel.sh
```

This builds the general modules, then the pinned ELF certificate, the
seven witness cases and the sharp bounds. The audit checks every theorem
in those modules, including generated auxiliaries. It allows only
`propext`, `Classical.choice` and `Quot.sound`. This check requires no
compiler, Python or execution of any ELF input.

For independent native tests use Linux x86-64, glibc, GNU ld.bfd,
Python with pyelftools and the corresponding C and C++ compilers.
Use fresh output directories. These commands build and run the fixtures.

```sh
bash formal/experiments/data_replay.sh "$(mktemp -d)" gcc
bash formal/experiments/data_replay.sh "$(mktemp -d)" clang
```

Each compiler runs 14 installations in C17 and C++17 with C linkage.
The replay checks the same client and providers within each campaign,
records loader diagnostics, compares the results to the Lean reader and
rechecks a generated certificate in the kernel. Six extra files per
configuration with unsupported relocation or instruction shapes go to
the reader only. The pinned proofs use one particular file layout.
Different compiler or linker releases can produce an unsupported shape.
CI checks the pinned proofs and separately generates native reports and
certificates on both compiler lanes.

The second replay in the same script builds fresh baselines, locates
the four-byte edit at offset 4096 and checks 20 first words, including
zero, 0x80000000 and 0xffffffff. It observes all 16 successful exit bytes
on Linux for each build. Those executions sample the word space. The
quantifier over all 32-bit values comes from the Lean proof.

## Trust and exclusions

The semantic boundary is a supplied inventory, ELF64 little-endian
program headers and file-backed segments, GNU version tables, SysV hash,
distinct strong providers and eager binding. The owner uses a read-only
first segment and a writable segment ending within three pages. Its
single explicit signed addend must be nonnegative and point to an aligned
initialized word separate from the pointer. The function providers each
fit two pages. The code grammar, saved return slot and register subset
are explicit. All successful executions terminate in this profile.

The proof covers the definitions in Lean. Correspondence with Linux
mapping, glibc discovery and lookup, the actual CPU and system call,
and correctness of the native probe and capture remain external.
Compiler correctness and source-language meaning are separate. C++17
with C linkage exercises no virtual dispatch or exceptions.

There is no general search path, weak or hidden lookup, interposition,
COPY, TLS, IFUNC, lazy binding, RELRO transition, constructor, BSS read,
overlapping writes, concurrent mutation or modeled access fault here.
The [relay model](RELAY_GRAPH.md) handles certain divergent tail calls.
Combining its cycles with these data reads requires a new composition
theorem. See the [coverage map](VERIFICATION_COVERAGE.md) for the wider
scope and the limitations on finite certificates.
