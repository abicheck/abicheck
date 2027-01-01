# Ordered startup, RELRO and an unchanged client

A missing `slot` can stop the load after `peer` has bound successfully.
On Linux with glibc 2.41 the required provider and the right reader
already have read-only pages at that point. The left reader has begun
relocation. Its own page is still unsealed in the recorded sequence.
There is no constructor snapshot or call result for this run.

The [previous experiment](LOADER_PHASES.md) compared the final contents
of loaded segments. This one compares an ordered stream of diagnostics
and successful protection requests, including runs that stop early.

The [discovery check](DISCOVERY.md) adds the preceding diagnostics,
file operations and mapping geometry. It retains the winning directory
and preload presence separately, which distinguishes more views.

## What is finite

Fix the [two-reader profile](OWNER_SELECTION.md). Retain the roles of
the objects, the order of version checks and rejections, starts of
relocation, binding winners, missing imports and protection events.
Forget addresses, file identities, the bytes stored, initialization
messages and the client's results. Exactly **ten** sequences of these
marks are possible. Each occurs with the same executable.

| Last stage reached | Distinction retained in the marks | Sequences | Possible store lists per input |
| --- | --- | ---: | ---: |
| Dependency missing | No version checks | 1 | 1 |
| Version refused | Both reader checks fail | 1 | 1 |
| Missing `peer` | Required provider sealed | 1 | 2 |
| Missing `slot` | Two possible winners of `peer` | 2 | 2 |
| Successful binding, one provider | Both names in required object | 1 | 2 |
| Successful binding, two providers | Two independent winner choices | 4 | 4 |

[SealAtlas.same_iff](lean/AbiLean/SealAtlas.lean) proves equality of
sequences exactly when the two computed classes agree.
[SealExamples](lean/SealExamples.lean) uses file facts checked against
the pinned ELF bytes to realize every class.
[SealClosed.realized_iff](lean/SealClosed.lean) proves both directions
for executions at every allowed placement and 64-bit debugger address.
[SealSharp.inputs_lower](lean/SealSharp.lean) proves that fewer than ten
concrete deployments cannot cover all ten sequences.

[SealFamilies.reduce](lean/AbiLean/SealFamilies.lean) quantifies over
arbitrary families of whole deployments. Some subfamily of at most ten
members preserves **every** existential and universal predicate of the
ordered marks. A proof of existence does not locate a representative
in an unknown family. The guarantee and possibility theorems distinguish
one bad alternative from a first difference in every alternative.

### Different client contracts

* **Startup marks.** If the old client returned, preserving the full
  sequence is a stronger requirement on loading than successful binding.
  [SealSharp.changed](lean/SealSharp.lean) proves a necessary and
  sufficient local witness at the first pair of unequal marks.
  Its seven possible causes are an absent dependency, version refusal,
  missing `peer`, missing `slot`, changed `peer` winner, changed `slot`
  winner and a change in whether the earlier provider is relocated.
  All seven are needed with these definitions. A winner can change before
  a later missing name. [SealMismatch](lean/AbiLean/SealMismatch.lean)
  records the shared prefix and the two different marks.
* **Returned words and process exit.** Under their own observations
  [SealContract](lean/AbiLean/SealContract.lean) proves the loss
  equivalences. [SealClosed](lean/SealClosed.lean) retains the lower
  bounds of 30 and 23 labels respectively. The exit contract here
  requires a normal return. A loader refusal with the same numeric
  exit code does not fulfill it.
* **Independence.** `SealSharp.unchanged` adds an earlier object supplying
  neither requested name. The marks change, the full client report stays
  identical. Conversely `SealClosed.all_pairs` realizes all 2⁶⁴ ordered
  pairs of 32-bit results under the same single-provider marks. The
  replacement file is fixed before the load addresses are chosen.
  An ABI regression, a source API rejection and a changed application
  result need separate criteria.

## Contract and proof chain

Keep the [startup domain](LOADER_PHASES.md#contract) with immediate
binding, SysV hash, strong versioned imports and two fixed PIC readers.
The placement condition separates the reserved ranges of the executable,
the readers and both possible data providers. It is a separate hypothesis
of the correspondence theorems and an executable check in the receipt
verifier. The directory map and optional earlier provider are inputs.

1. [SealRange](lean/AbiLean/SealRange.lean) reads program headers from
   ELF bytes. There must be one nonempty file-backed GNU_RELRO record
   within the writable load of the two-load layout. At the relocated
   address, round **both endpoints down** to multiples of 4096. This
   includes leading page padding and excludes an incomplete last page.
   [SealDomain](lean/AbiLean/SealDomain.lean) requires exactly the second
   page of each selected image to be covered. A genuine dependency miss
   ends discovery before this check. An unsupported selected layout has
   no verdict. Unselected files can contain arbitrary bytes.
2. [SealLookup](lean/AbiLean/SealLookup.lean) proves agreement between
   the staged decisions and graph-wide version checking, symbol resolution
   and physical RELA writes. A winning earlier definition of `peer` remains
   observable even if `slot` is missing. [SealScript](lean/AbiLean/SealScript.lean)
   gives an ordered protocol with blocks of hidden stores.
3. [SealLoop](lean/AbiLean/SealLoop.lean) initializes the cache and
   re-reads the active tables in evolving memory at each index. A
   terminating execution exists for each permitted order. Its projection
   preserves the committed words, final memory, stop and caller outcome
   of the previous profile. In particular, the order *inside* a partial
   failure prefix may differ. The [permission checker](lean/AbiLean/SealAccess.lean)
   rejects a later store that overlaps any closed page. It exposes the
   first such store, a prior seal and an intersecting byte.
   [SealRights.safe](lean/AbiLean/SealRights.lean) proves safety from
   placement, ELF bounds and the protocol for every permitted history.
4. [SealCertificate](lean/AbiLean/SealCertificate.lean) connects the
   files to execution, refusal or the two calls and their report.
   At fixed inputs the marks and report are unique. The hidden order
   need not be unique. [SealProjection.histories](lean/AbiLean/SealProjection.lean)
   enumerates exactly the possible store lists without duplicates.
   No store may cross a visible block boundary. In one provider's block
   its two RELATIVE stores may swap. A successful binding of an import is
   followed by its one GLOB_DAT or JUMP_SLOT store before the next mark.
   [SealOrder](lean/AbiLean/SealOrder.lean) proves the general criterion
   for recovering the order even with repeated marks and duplicate stores.

These block boundaries and the startup-before-relocation convention are
**assumptions of the protocol**. The count of two or four orders concerns
the model. A concrete loader may impose additional order. The observed
protection calls constrain when a store could still succeed. They do not
report the individual user-space stores or table reads.

## What was measured

New runs of 25 configurations for each of GCC 14.2 and Clang 19.1 in
C17 and C++17 used glibc 2.41, binutils 2.44, strace 6.13 and 4096-byte
pages. The C++ readers use C linkage. These are the same configurations
as the earlier series, including the adjacent-table case.

| Quantity | Total across the four builds |
| --- | ---: |
| Traced client processes | 100 |
| Returned normally | 60 |
| Missing dependency, version, peer, slot | 8, 8, 16, 8 |
| Version checks and individual rejection messages | 368 and 16 |
| Starts of relocation and successful binding messages | 332 and 248 |
| Successful read-only protection calls on selected images | 308 |
| Relocation words reconstructed in the model | 488 |

The [collector](experiments/seal_native.py) traces fresh test programs.
It records the byte counts returned by stderr writes, successful
`mprotect` calls and the exit syscall. A separate ordinary client run and
two-word probe check the outcome and binding winners. Their address
spaces are independent. The experiment does not join a previous snapshot
and this log into one concrete execution.

[SealNames.verify_iff](lean/AbiLean/SealNames.lean) combines the following checks.

* Verify the dependency names and versioned import keys in the input
  files. Use the two-directory list in actual search order.
* [SealOffsets](lean/AbiLean/SealOffsets.lean) derives the exact byte
  offset of each protection operation from the numerical syscall stream.
  It checks total length, line boundaries and repeated calls. Splitting
  one successful write into two positive counts has no effect.
* [SealText](lean/AbiLean/SealText.lean) reconstructs every stderr byte
  from the first version check through the final diagnostics, including
  the initialization messages, or the last error line on a dependency
  miss. Each selected protection must occur at its predicted offset,
  address and length. One optional final protection outside all reserved
  ranges is allowed on success before the initialization messages.
* [SealTranscript](lean/AbiLean/SealTranscript.lean) relates the
  exact suffix, ordered tokens, process status and theoretical execution.
  The glibc profile uses exit status 1 for the version check and 127
  for dependency or symbol errors. These are profile-specific choices.

The compiled Lean CLI accepted all 100 archived traces. The Python
[raw controls](experiments/seal_controls.py) reject 16 changes per build.
For each C17 compiler build the [CLI controls](experiments/seal_negative.py)
accept a split write and reject 11 changes, including a changed symbol
in stderr with the tokens unchanged, and a page closure moved across
a binding to a different line boundary. The general equivalences are
kernel proofs. Running the CLI on files is an empirical check.

## Reproduce

With Lean and Lake 4.15.0, run the pinned proofs from the repository root.

```sh
bash formal/experiments/seal_kernel.sh
```

CI uses `--reuse-phase` only after the preceding kernel chain succeeds.
[SealAudit](lean/SealAudit.lean) checks every new theorem, including
auxiliary declarations, for dependencies outside the three standard axioms.

For fresh measurements use the Linux tool versions above, Python with
pyelftools, native GCC/G++, Clang/Clang++ and permission to trace a
freshly spawned test process. Put the native compiler directory before
Lean's bundled Clang on PATH. A different glibc build may emit different
diagnostics. The native replay is separate from the kernel CI step.

```sh
out=$(mktemp -d)
bash formal/experiments/seal_replay.sh "$out/gcc" gcc
bash formal/experiments/seal_replay.sh "$out/clang" clang
```

To validate saved evidence after building the Lean modules, use these
commands. They only read the archived ELF files.

```sh
python -B -m formal.experiments.seal_compare "$out/gcc" --out "$out/check.json"
python -B -m formal.experiments.seal_controls "$out/gcc/c17"
python -B -m formal.experiments.seal_negative "$out/gcc/c17"
```

## Trust boundary

The proof assumes the supplied bytes, PID field, original path strings,
file associations, ASLR bases and numerical syscall projection. The
[Python adapter](experiments/seal_log.py) checks the initial search,
mapping prefix, request paths and syscall syntax. Lean verifies the
specified suffix. The prefix, completeness of acquisition, environment,
compiler, OS, hardware and execution of compiled checks remain external.
No debugger pointer was measured here. The CLI uses zero for the modeled
parameter and unused aligned reservations for absent objects.

The instruction images remain fixed. Read-only protection is modeled
as a restriction on later relocation stores. The proof excludes
additional constructor writes, interleaved threads, remapping and
post-entry mutation. The exact correspondence between a particular
glibc implementation and the model still requires independent evidence
for internal reads, writes, the cache, control flow and progress.
GNU hash, default versions, TLS, IFUNC, lazy binding, virtual C++
dispatch and general source translation remain open.
