# Reading a versioned object from a replacement library

An unchanged executable reads `pair.inner.x`. The original client loads
the word at offset 4. The new library exports a four-byte `pair` at the
same symbol version. On Linux the loader still binds it, the CPU reads
four zero bytes beyond the symbol, and the process exits normally.
In one run even the old value was zero. A check of the exit status or
the full register value alone would have missed the loss of storage.

[ExportBoundary.complete](lean/AbiLean/ExportBoundary.lean) proves a
finite classification for the profile below. Two successful matched
builds are the inputs. The outcome of running the old client with the
replacement is derived. A failed input check means **outside the
profile**. It cannot be reported as a loader or language failure.

## What counts as a loss?

For this profile the binary contract is specific to the accessed
range. It does not require the size of every export to stay constant.

| Contract | Observation | Possible local evidence |
| --- | --- | --- |
| Direct source use | Acceptance by the [header semantics](HEADER_SOURCE.md) | Both matched releases must accept this use. Rejection belongs to the wider source-only contract. |
| Frozen binary safety | Binding and all four bytes inside the exported symbol | Missing version, missing name after successful version admission, or insufficient extent at the old offset |
| Frozen behavior | A safe read returning the old full integer | Any of the three failures above, a displaced field returning a different value, or a changed value at the same position |
| Rebuilt behavior | Full integer from each separately matched executable | Different value at the selected source path |

The frozen value comes from **new storage at the old offset**. In the
[caller-owned example](RECORD_REPLACEMENT.md) it comes from old storage
at the new offset. Neither a rearrangement with equal values nor a
change to an unread sibling has to be a loss. The `displaced` label
reports an observed inequality at different positions. It does not
ascribe a unique historical cause to a simultaneous initializer edit.

[ExportLoss](lean/AbiLean/ExportLoss.lean) checks the local facts without
running the replacement. For any policy over axes and either inclusion
direction, failure is equivalent to the existence of an enabled axis
with a witness from the six-entry catalog. A failed axis has exactly
one diagnosis under the stated priority. Several axes may fail.
[ExportWitness.realized and indispensable](lean/ExportWitness.lean)
show that every label is needed if the same witness predicates are
retained. Other ways to group explanations are possible.

## Where does coverage begin?

1. [ExportAgreement.Scope](lean/AbiLean/ExportAgreement.lean) describes
   the two releases by grammar, binding, LP64 layout, storage and file
   structure. A directly selected nonnegative int is initialized within
   the existing nested-record grammar. Each declared type meets the
   object-size bound. An inductive store of the entire object must
   occupy a file-backed load. The declaration supplies the displacement
   for that release's reader. No returned integer, cross-binding or
   compatibility assumption occurs in this predicate.
2. [ExportBuild.check](lean/AbiLean/ExportBuild.lean) extracts the
   initializer cells, position, import and provider from the raw inputs.
   `ExportAgreement.accepted` proves acceptance **if and only if** the
   independent scope holds. It permits different sizes across releases.
   [ExportAdapter](lean/AbiLean/ExportAdapter.lean) separately checks the
   four byte templates used in the experiment. It recovers the original
   logical header, reader path, ELF name and version from the generated
   declaration, definition, reader and linker script. The optional GNU
   asm label changes the ELF name. This extra template check is specific
   to `pair.inner.x`, two names and two versions.
3. [ExportParse](lean/AbiLean/ExportParse.lean) and
   [ExportTables](lean/AbiLean/ExportTables.lean) process one ELF64
   x86-64 ET_EXEC and one object-only ET_DYN. One DT_NEEDED matches
   the selected file and SONAME. A strong version requirement checks
   names and hashes against the base and public VERDEF nodes. The
   one-bucket SysV hash chain may list the absolute version symbol
   before the global STT_OBJECT. The single RELA entry is
   R_X86_64_GLOB_DAT with zero addend and an aligned writable GOT slot.
   [ExportLink.resolved_iff](lean/AbiLean/ExportLink.lean) reduces those
   lookups to comparing the decoded version and name in this profile.
4. [ExportMemory](lean/AbiLean/ExportMemory.lean) writes the relocated
   pointer in little-endian order. The write preserves the code page
   and the object's bytes. The proof allows every page-aligned DSO
   bias at or above `0x402000` with the entire 12 KiB window below or
   ending at `2^47`. The provider's first page starts at file offset
   and virtual address zero. The object is four-byte aligned.
5. [ExportCPU](lean/AbiLean/ExportCPU.lean) steps through a local CALL,
   a RIP-relative GOT load, a 32-bit load with zero or nonnegative
   disp8/disp32 displacement, RET, two moves and the exit syscall. The
   local reader returns after four steps and exits after seven for
   every initial modeled register value. This data path has no PLT
   call to the provider. The [versioned function path](DSO_SCOPE.md)
   is a separate proof.
6. `ExportLink.returns_iff` proves safe return of value `v` exactly
   when binding succeeds and the new initializer has `v` at the old
   position. There is no extra mixed-fit premise. `ExportLink.physical`
   predicts the actual file word and low exit byte for any access
   within the first mapped page, including reads past the symbol.
   [ExportPolicy.translation](lean/AbiLean/ExportPolicy.lean) proves
   equality of the modeled and reference observations, including
   contract refusal. `ExportBoundary.certified` instantiates the
   [general coverage boundary](COVERAGE_BOUNDARY.md). In this
   terminating deterministic fragment every loss has finite evidence.

## Which inputs are indispensable?

For an observation function and a contract, `ExportBoundary.maximum`
gives a necessary and sufficient condition for any sound partial
classifier to answer on an input. All admitted inputs with the same
observation must agree on the verdict. This is an information bound.
It requires no computability assumption and gives no general algorithm
for deciding the condition.

| What the observer receives | Result proved by Lean | Concrete witness |
| --- | --- | --- |
| Filename, unchanged executable and both DSOs | Sufficient for binary safety and frozen behavior. Insufficient for rebuilt behavior. | `matched` and `hidden` have identical observed files. Rebuilding returns 7 and 11. |
| Filename and both DSOs only | Insufficient for binary safety | `safeSmall` and `unsafeSmall` read offset 0 and offset 4 in the same four-byte replacement. |
| Filename and both DSOs only | Insufficient for frozen value preservation | `sibling` and `otherReader` observe different positions in the same old and new objects. |
| All three process exit statuses | Insufficient for frozen value preservation | `matched` and `wide` both give `(7,7,7)`. In the latter, EAX changes from 2128394759 to 7. |

The first three collisions force every sound partial yes/no classifier
on those inputs to return unknown. They apply even if computing time
is unlimited. They do not rule out using additional evidence such as
the source or a rebuilt client.

## Replay

Run from the repository root with Lean 4.15.0. The first command uses
the committed [complete ELF byte literals](lean/ExportWitness.lean).
The other commands need Python with pyelftools. Fresh capture requires
Linux x86-64, 4 KiB pages, glibc, GCC, G++, Clang, Clang++, GNU as,
ld.bfd, strip with `--strip-section-headers` and strace.

```bash
bash formal/experiments/export_kernel.sh
work=$(mktemp -d)
bash formal/experiments/export_replay.sh "$work/fresh"
bash formal/experiments/export_replay.sh "$work/read" --replay "$work/fresh/native"
cmp "$work/fresh/ExportWitness.lean" "$work/read/ExportWitness.lean"
```

The archived run used GCC 14.2, Clang 19.1.7, GNU binutils 2.44 and
glibc 2.41. GNU strip removed section metadata after linking. The
harness verifies the remaining 4096 bytes against the linked image
apart from the section directory fields. These are the actual files
executed under strace. Across four language/compiler combinations
the run produced four distinct executables and nine distinct DSOs.
Each combination ran 12 direct clients, 12 layout probes and 30
distinct matched or mixed pairs for 19 scenarios. Shared runs count
only once. The 120 ELF launches include two loader refusals per build
and three reads outside the symbol per build. No out-of-bounds source
expression is compiled in the matched programs.

[export_native.py](experiments/export_native.py) checks file bytes,
loader logs, full syscall arguments and parent statuses. Archive replay
does not execute archived programs. [export_images.py](experiments/export_images.py)
proposes ELF summaries and [export_tables.py](experiments/export_tables.py)
emits proofs. The kernel rechecks the summaries, adapters, diagnoses
and outcomes. Five negative combinations exercise a wrong displacement,
short extent, unread sibling, version and symbol mismatch in a proposed
matched release. Changes in compiler or linker output may need a new
certificate. CI checks the committed proof in the Lean job and
independently rebuilds the Linux experiment in the native job.

## Trust and next obligations

The proofs apply to the stated grammar and instruction, memory and
loader semantics. They do not verify a C or C++ compiler, GNU ld,
strip, glibc, the Linux page mapper, CPU implementation, stack or
trace provenance. Calls use an abstract saved continuation. Code is
immutable. First-page accessibility beyond a symbol is an explicit
mapping assumption. No C or C++ defined behavior is inferred from
such an access. No claim is made about any read crossing that page.
The mixed incompatibility is an observable contract violation even
when the hardware returns normally.

The next loader obligation is selection among multiple definitions.
Then distinguish a pointer relocated into the DSO from an executable
copy relocation, including its destination size and symbol preemption.
For mixed-width records, add alignment and padding without equating
padding bytes to field values. General C++ object lifetime, overload
resolution, nontermination, interleavings and arbitrary machine code
remain outside this result. Neither the scenario count nor the six
witnesses change the [scheduled registry denominator](VERIFICATION_COVERAGE.md).
