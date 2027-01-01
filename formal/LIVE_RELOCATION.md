# Relocations with live metadata reads

In the `partialPeer` experiment, the right reader finds its symbol in
the earlier provider. The left reader then fails to find its symbol.
The loader stops **before relocating the earlier provider itself**.
So lookup precedence alone cannot tell us which writes have already
happened when a replacement fails.

The [provider selection proof](OWNER_SELECTION.md) uses metadata decoded
before the first write. This extension starts from the same ELF files
and gives the loader a second semantics. It fetches the metadata again
from current memory before each write and before deciding to stop.
It proves when both semantics give the same client report.

The [startup and snapshot extension](LOADER_PHASES.md) accounts for
changes to the dynamic entries themselves, adds a cache and checks
captured file-backed bytes. The reference loop below starts before
any of its own relocation writes and treats the tags as unadjusted.

## Contract and inputs

The contract keeps the Linux x86-64 SysV LP64 client, its two PIC
readers, eager binding, directory selection, strong versioned requests
and the same nine post-binding page policies. There is one required data
library and at most one earlier data provider. Each leaf exports two
pointers. A missing required file ends the search before relocation.
A present file outside the grammar can leave the input unsupported.
The earlier provider is already in scope. The search itself still
uses a fixed filesystem snapshot.

The executable and DSO mappings come from program headers fixed at load
time. Their load bases must satisfy [Placed](lean/AbiLean/OwnerPlacement.lean).
The following table lists the inputs to a fresh round of decoding.
Sizes are in bytes. Each image also contributes its **entire**
`PT_DYNAMIC` segment, including the terminating and padding rows.

| Image | Strings | Symbols | Version indices | Version definitions | Version needs | SysV hash | RELA |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Client | DT_STRSZ | 72 | 6 | — | 64 | 24 | 48 at DT_JMPREL |
| Each reader | DT_STRSZ | 96 | 8 | 56 | 32 | 36 | 24 at DT_RELA |
| Each data provider | DT_STRSZ | 96 | 8 | 56 | — | 36 | 48 at DT_RELA |

[LiveMap](lean/AbiLean/LiveMap.lean) proves that each successful file
read agrees with the initial byte map at the relocated address.
[LiveTags.restored](lean/AbiLean/LiveTags.lean) reconstructs the tag
sequence from the two words of each dynamic row. Those tags determine
where [LiveSlices](lean/AbiLean/LiveSlices.lean) reads the remaining
tables. Its three `*_exact` theorems relate equality of the complete
rows to agreement on all specified windows. [LiveRead](lean/AbiLean/LiveRead.lean)
then recovers dependency requests, symbol keys, targets and addends.

## Two checks with different guarantees

**A local layout check works across placements.** For a selected
file the command-line profile checks every metadata window against
the reserved image range and all relocation destinations in that image.
[LiveSpace](lean/AbiLean/LiveSpace.lean) and [LiveLayout.same](lean/AbiLean/LiveLayout.lean)
rule out interference from other images and from every earlier store.
This is an additional sufficient condition. It has been checked for
the pinned files. There is no proof here that it follows from the
previous ELF grammar. Failing this test gives no verdict on compatibility.

**A byte comparison works at a given placement.** The stronger
[LiveExact.single_fetches and dual_fetches](lean/AbiLean/LiveExact.lean)
give a necessary and sufficient condition for a precise property.
For every prefix of every permutation of the writes in the resolved
tape, each metadata window must read exactly its initial bytes.
Compare the eight encoded bytes of each store with initial memory
wherever they overlap a window. All such comparisons must agree.
Each complete window is initially mapped, as proved in the same module.
A store that preserves the bytes can pass even if it overlaps a table.

If the comparison fails, [LiveConflict.diagnose](lean/AbiLean/LiveConflict.lean)
identifies a write, window and byte address. Moving that write to the
front exposes a different fetch. The module includes abstract examples
of a benign overlap, a change at the last byte of a store and a second
store masking an earlier change. They illustrate the check on byte
maps. They make no claim about which overlapping stores glibc admits.

This criterion concerns **raw metadata**. A changed padding byte might
have no effect on a symbol or return. The check quantifies over more
orders than the standard refusal schedule. Failure alone does not imply
a different verdict in a particular execution.

## From the loop to the result

[LiveLoop.Run](lean/AbiLean/LiveLoop.lean) starts with a memory and an
index. The decoder reads the current memory. If the index equals the
number of writes, the loader consumes the end status. Otherwise it
performs the write at that index and continues in the updated memory.
The relation takes no initial plan or step bound as input. Each fresh
round computes all requests up to the first failure. This is a reference
semantics for these records. It does not claim that glibc re-parses
every table at every step.

[LivePlan](lean/AbiLean/LivePlan.lean) separates version checks, relative
pointer initializers and named bindings. The default order follows the
observed object order in the fixtures. Required provider first, then
right reader, left reader, optional earlier provider and client. The
following prefixes count only the modeled eight-byte stores.

| Last result | Committed writes in order | Count |
| --- | --- | ---: |
| Missing required file | No relocation loop | 0 |
| Required version absent | No writes | 0 |
| Missing `peer` | Two RELATIVE writes in the required provider | 2 |
| Missing `slot` | The same two, then the right GLOB_DAT | 3 |
| Ready with one provider | Both RELATIVE, both GLOB_DAT, both JUMP_SLOT | 6 |
| Ready with two providers | As above, with two extra RELATIVE writes after the readers and before the client | 8 |

[LiveInstall](lean/AbiLean/LiveInstall.lean) permits every permutation of
a fully resolved plan and preserves the ordered prefix on refusal. At a
fixed placement the exact byte check suffices for the same execution
theorems. [LiveDrive](lean/AbiLean/LiveDrive.lean) implements the loop
and proves that seven or nine decodes, including the final test, suffice.
Failure to decode or running out of fuel cannot stand for a modeled
refusal. The finite-run proofs exclude an infinite relocation loop
under these hypotheses.

[LiveExecution](lean/AbiLean/LiveExecution.lean) feeds the committed
sequence to the memory read by the CPU. The existing instruction
semantics gives both returns or the first access fault, retaining the
first value on a second-call fault. [LiveTrace.projection and coverage](lean/AbiLean/LiveTrace.lean)
prove both directions between the executable inspector and the traced
relation. Membership in the declared input domain is equivalent to
existence of a unique trace and report for each fixed order, placement
and mode. A different scheduler may change the trace. The projected
report stays invariant.

[LiveCertificate](lean/AbiLean/LiveCertificate.lean) proves the two
loss equivalences after a successful old run. [LiveMinimum](lean/LiveMinimum.lean)
checks that the earlier witnesses survive the new layout condition.
The same **30** pair diagnoses and **23** exit diagnoses remain
irredundant with these meanings on the pinned host. Its `all_pairs`
constructs a permitted file for every pair of unsigned 32-bit results.
The file works for all permitted placements and schedulers with open
pages. [LiveRealized.no_detector](lean/LiveRealized.lean) shows that
even all nine event reports can still hide whether the two addresses
coincide.

## Reproduce

Use Lean 4.15.0 in the repository root for the pinned kernel checks.

```sh
bash formal/experiments/live_kernel.sh
```

Only use `--reuse-owner` immediately after a successful
`owner_kernel.sh` build in the same directory. [LiveAudit](lean/LiveAudit.lean)
checks transitive dependencies of the new theorem declarations.
The permitted axioms are `propext`, `Classical.choice` and `Quot.sound`.

For fresh Linux x86-64 runs use glibc, 4096-byte pages, GNU as and
ld.bfd, Python with pyelftools, GCC with G++ and Clang with Clang++.
Put the native compiler directory before Lean's bundled Clang on PATH.
Use a new or empty directory per compiler.

```sh
gcc_out=$(mktemp -d)
clang_out=$(mktemp -d)
bash formal/experiments/live_replay.sh "$gcc_out" gcc
bash formal/experiments/live_replay.sh "$clang_out" clang
python -B -m formal.experiments.live_tables \
  "$gcc_out"/images/{c17,c++17} "$clang_out"/images/{c17,c++17} \
  --out "$gcc_out/combined.json" --boundary "$gcc_out/boundary"
```

Each campaign retains ELF files, loader traces, native receipts,
`tables.json`, `control.json` and `checked.json`. To compare them again
without executing any archived ELF, build `AbiLean.LiveTrace` and
`AbiLean.AliasJson` under `formal/lean`, then run
`python -B -m formal.experiments.live_compare "$gcc_out" --out "$gcc_out/rechecked.json"`.
The CI kernel job checks the pinned proofs. The compiler matrix audits
the image ranges and generates the adjacent control. The full live
comparison above is a separate replay.

## Native evidence and trust

[Live tables](experiments/live_tables.py) reads program headers and
dynamic records independently. Across the original 96 deployments,
204 file paths including shadowed candidates contained 16 distinct
modeled ELF images. Their 114 metadata intervals and 30 writes gave
212 within-image table and write comparisons. All were disjoint.
The separate probe and libc observer are excluded from these counts.

A [linked control](lean/LiveBoundary.lean) adds one deployment per
compiler and language. Its full PT_DYNAMIC is [7888, 8144), DT_RELA
is [8144, 8192) and the first destination is [8192, 8200). All three
intervals touch without sharing a byte. The frozen executable returns
119. The probe reports (7, 7). Lean checks the complete file and the
result for all nine modes, including any unused later file.

Across these 100 cases on GCC 14.2, Clang 19.1, binutils 2.44 and glibc
2.41, 40 failed before the first call. The 60 linked deployments gave
300 instrumented observations over five modes. Of these, 132 returned
both words, 120 faulted in the first reader and 48 in the second.
The five predictions for each pre-call refusal reuse that refusal.

[LiveInspect](lean/LiveInspect.lean) executes one live loop per case at
fixed model addresses and derives the five page-mode reports by the
proved projection. [Live comparison](experiments/live_compare.py)
checks the route, events, stop and **488** committed stores including
repetitions across languages and compilers. Loader logs supply object
order and binding winners. The comparison reconstructs store addresses
and values from ELF records, symbol tables and the chosen load bases.
It does not measure individual memory stores or actual ASLR addresses.

Trusted steps include file capture, toolchain execution, tracing, the
observer and the correspondence of the specified maps, eager lookup
rules and instruction transitions to Linux and hardware. Generic glibc
search, dynamic loader bookkeeping writes, GNU hash lookup, IFUNC, TLS,
lazy binding, constructors, recovery from signals, concurrent changes
and independent policies for each mapping remain open. C++ readers
use C linkage. These theorems do not establish general source API or
behavioral compatibility.
