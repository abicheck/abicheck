# When do short replacement tests cover every successful client schedule?

For two fixed PIC readers, Lean proves a **finite, complete test suite**
for a directional compatibility question. Can a replacement reproduce
the answers of **every finite successful sequence** of the original
client commands? There is no bound on sequence length. For the archived
baseline, seven successful prefixes suffice. The proof uses the rules
for opening a reader and fetching a word. A count of passing runs alone
would give no such guarantee.

This is one Linux x86-64 SysV LP64 profile. A refused open is a binary
loading failure. The client also requires the exact returned word, so a
changed value can violate this behavioral contract with an unchanged
calling convention. The client is built once per compiler and language.
This experiment has no source API rebuild or C++ object model.

## The universe and the denominator

The two readers are unchanged. A provider family maps five persistent
file keys to admitted byte arrays. A replacement may change the arrays
at any of the keys. The name of a key does not constrain its contents.
A single path can be published from any key. Only the original key
allows writes, through an already open description. A completed write
sets both unsigned 32-bit words. A client may hold A, B, both or neither.
A second open of a live reader, a read through a closed handle or an
open without a published provider lies outside the command contract.

[Step and Run](lean/AbiLean/TimedSession.lean) specify the observations
inductively, separately from the [command interpreter](lean/AbiLean/TimedState.lean).
An open with no resident provider consults the path. The first successful
open pins the provider until the last close. Failed opens preserve the
previous state. These are rules of this profile. A successful baseline
requires every open to succeed and every command to be legal. It may end
with live handles. A complete recorded log additionally requires all
handles closed and can contain failures and recovery.

[TimedContract.complete](lean/AbiLean/TimedContract.lean) proves that
inability to reproduce a successful baseline is equivalent to a unique
first index and label. The replacement runs through the common prefix
and the first differing answer. A suffix after a refusal is unnecessary.
Each reader can encounter a version refusal, missing symbol or changed
word. All six labels are necessary with reader and observation preserved.
This is a classification of first answers. Different internal causes of
one answer can share its label.

[CoverageBinary.binary](lean/AbiLean/CoverageBinary.lean) proves that
when the contract retains successful commands and hides returned numbers,
the ten cold checks of open availability decide preservation. The generated
`TimedTables.separates` checks that replacing the original by the new
provider preserves this binary contract but loses a required returned
value. Both results instantiate the [general theory](COVERAGE_BOUNDARY.md).

### Why eleven probes suffice

[TimedSuite.complete_iff](lean/AbiLean/TimedSuite.lean) is uniform over
both admitted families. Each probe starts with empty state. It publishes
one key, opens one reader, reads and closes. Ten probes cover every
key and reader. The eleventh publishes the writable key, writes (6,27),
then opens, reads and closes B. Only successes of the original are
obligations. A mismatch anywhere implies a failing closed baseline with
at most five commands by `short_iff`.

1. A successful cold read fixes both the ability to open and the
   initial answer. On an immutable provider that answer is permanent.
2. On the writable provider A reads the lower word as of the first
   open. B can read that same frozen word or the current upper word.
   A write of unequal values distinguishes these rules even when the
   original words happened to coincide.
3. Equal answers therefore follow for arbitrary previous and current
   word pairs. Induction over the original run preserves live handles,
   the pinned key, its original contents at acquisition and the current
   backing values. This also handles publications, closing the initial
   reader while another remains and reopening after the final close.

The suite is sufficient. The proof makes no claim that eleven is the
minimum across all possible experimental designs.

### Which prefixes were actually measured?

For the original seven ELF files, four cold probes would be refused
(A on the missing slot, B on the missing peer and both on a wrong
version). The other six and the write probe occur in the 24 archived
transcripts. For the new provider the harness first publishes the old
provider and immediately replaces it before opening.

| Published object | Required A prefix | Required B prefix |
| --- | --- | --- |
| Original | `baselineAB` | `baselineBA` |
| Replacement | `publishBeforeAB` | `publishBeforeBA` |
| Missing peer | `peerAB` | — |
| Missing slot | — | `slotBA` |
| Wrong version | — | — |
| Original after writing (6,27) | — | `writeBeforeBA` |

[TimedBasis.exact_iff](lean/AbiLean/TimedBasis.lean) and the generated
`TimedTables.all_schedules` prove that for **any admitted candidate**
replaying all successful prefixes of these logs in the model is
equivalent to preserving every successful finite schedule. The candidate
can be outside the archive. The proof checks that all seven probes occur
and that the original logs are valid. Matching here means reproducing
the recorded commands and answers under the candidate semantics.
No arbitrary future Linux execution is quantified over by this theorem.

### Branching clients and infinite runs

[TimedClient.replay_iff](lean/AbiLean/TimedClient.lean) and the generated
`TimedTables.all_clients` give the same criterion for inclusion of
successful trajectories of **every** client defined by this interface.
A client has its own state, may choose a request nondeterministically,
branch on the reply and take internal steps without making a request.
Every old infinite trajectory has a matching trajectory with the same
client states, commands, answers and silent steps. This covers infinite
activity and permanent client silence. Conversely, a finite successful
script embeds in an infinite path by appending silent steps. The proof
extracts the finite script from any matching path.

This is trace inclusion from the successful old behavior into the new
behavior. It does not forbid new paths on formerly failing requests.
The loader remains deterministic and completes each supported command
in one transition. The theorem cannot exclude a hang inside glibc or
prove that all possible kernel schedules have the same observations.

### A counterexample to testing only cold opens

At the writable key put the missing-slot provider. Only B succeeds,
reading the first word. Replace it with the ordinary two-export provider
with its second word initialized to 7. The ten directional cold checks
all pass. A restored export adds no obligation. B returns 7 in both.
After writing (6,27) before opening, B returns **6 versus 27**. The first
difference occurs at the fourth command. The generated
`TimedTables.cold_insufficient` rechecks the extra ELF made by setting
file byte 8192 to 7. The separate contrast experiment runs the same client
on both providers with the same fixed command sequences.

## From the bytes to a return

* [TimedLookup.parse_iff](lean/AbiLean/TimedLookup.lean) characterizes
  the reader and provider grammar. There is one local dependency
  `libshared.so.1`, a `TAG_1.0` requirement, two provider RELATIVE
  records and one GLOB_DAT per reader. It checks version, ordered
  effects including partial failure, symbol resolution and the file
  offsets supplying all eight operand bytes. The provider is 13,088
  bytes. A targets virtual offset 12284 and B targets 12284 or 12288.
* [TimedHistory](lean/AbiLean/TimedHistory.lean) derives the successful
  acquisition from which each live mapping survived.
  [TimedPayload](lean/AbiLean/TimedPayload.lean) expands a two-word
  write into eight byte events. [TimedPage](lean/AbiLean/TimedPage.lean)
  and [TimedWords](lean/AbiLean/TimedWords.lean) compute the page image
  at the first private store and subsequent reads. The file offsets
  are 8188 and 8192, on opposite sides of a 4 KiB boundary.
* [TimedSnapshot](lean/AbiLean/TimedSnapshot.lean) reconstructs complete
  backing arrays at **command boundaries** for the primary captures.
  It uses equality outside the payload and writes limited to (7,11)
  and (6,27). Each opening can be rechecked on the reconstructed array.
  The general suite allows arbitrary word pairs under the abstract
  payload rules. This stronger raw-array result has narrower premises.
* [TimedTransfer.accept_iff](lean/AbiLean/TimedTransfer.lean) relates
  accepted logs to a closed run with a [placed reader call](lean/AbiLean/TimedReader.lean)
  for each read. The four instructions from entry through the saved
  return use the relocated GOT entry, pointer and word. The projection
  handles either reader initializing the provider. It models each
  reader and provider separately, with disjoint placements. There is
  no instruction trace of the whole client or of glibc.

## A different question during relocation

[TimedClosed.through_binding](lean/TimedClosed.lean) starts with an
accepted [origin receipt](ORIGIN.md) and its verified startup. Keep
the original cache setup and placements. In a separate counterfactual
allow one selected DSO to receive finite lists of in-range backing writes
before each further relocation decision, including the terminal check.
Other objects retain their normal images. The next decode uses the
current private memory and the already committed prefix.

* [TimedLoop](lean/AbiLean/TimedLoop.lean) derives termination from the
  plan bound even when plans change. There are at most eight relocation
  stores after setup and one stop test. Failed decoding and a plan
  shorter than the committed prefix produce an unsupported result.
* [TimedRefresh](lean/AbiLean/TimedRefresh.lean) proves an exact test
  for agreement on scheduled metadata windows at the original prefixes.
  Agreement suffices for identical stores and stop. Changed bytes need
  not affect a decision. [TimedBreak](lean/AbiLean/TimedBreak.lean)
  identifies a differing byte with the last applicable file write before
  the observation or page detachment.
* [TimedLoss](lean/AbiLean/TimedLoss.lean) gives a necessary and sufficient
  first difference for the **store sequence and stop**. A shorter or
  longer sequence, a changed destination, stored value or stop status,
  and leaving support are distinct. Unsupported is a coverage gap.
  Even identical stores and stop can leave a different reader value.

The bound counts modeled decisions with finite intervening edits. It
does not establish progress of a Linux process. The native probe only
edits between completed commands. It cannot validate the precise timing
of a metadata fetch during a relocation.

## Measurements and trust

Linux x86-64, glibc 2.41, GCC and Clang with C17 and C++17 produced
24 distinct logs in each of four builds, with byte-identical input
DSOs and event logs across builds. The 96 primary runs had 1,688 events,
424 opens, 368 closes, 672 reads, 160 publications and 64 two-word
writes. Of the opens, 368 succeeded, 24 failed version checks and 16
each failed on slot and peer. The diagnostics counted 176 provider
lifetimes. [TimedObserved](lean/AbiLean/TimedObserved.lean) checks all
six first differences after the harness publications. These are
separate from the seven successful probes used for the suite.

A publication while the old provider was resident left (7,11) until
the last close. Reopening then gave (6,27). Writing through the open
old description exposed (7,27) while the first page was already private.
Restoring the file after loading the modified version gave (6,11).
This Linux observation about clean private pages is outside the portable
guarantees of MAP_PRIVATE.

Acquisition and authentication of files and logs, compilers, the
harness, kernel, glibc and correspondence to the modeled operations
remain trusted. Python checks file digests, event bytes and selected
loader diagnostics. Lean checks the embedded ELF bytes and normalized
events. Diagnostics do not expose every memory access or prove that
no hidden operation occurred. The assumptions exclude concurrent calls,
partial writes at observations, changing search paths, interposition,
lazy binding, extra users, unexpected unload behavior, mapping faults,
arbitrary ELF programs, callbacks and exceptions. The finite result
cannot determine all refusals after an already failing baseline,
a blocked loader, or nondeterministic loader outcomes. See the
[limits on finite evidence](LIFETIME.md).

## Reproduce

Use Lean 4.15.0 and the [origin prerequisites](ORIGIN.md#reproduce).
Fresh native experiments require the pinned fixture bytes, a compatible
glibc diagnostic format and a writable executable temporary directory.
The probe uses eager local opens, versioned lookup and serialized
requests. Archived replay treats binaries as data.

```sh
bash formal/experiments/timed_kernel.sh
out=$(mktemp -d)
mkdir "$out/inputs"
for cc in gcc clang; do
  python3 -B -m formal.experiments.origin_native --compiler "$cc" --out "$out/inputs/$cc"
done
bash formal/experiments/timed_replay.sh "$out/run" --origins "$out/inputs"
bash formal/experiments/timed_replay.sh "$out/check" --replay "$out/run/native"
cmp "$out/check/TimedTables.lean" "$out/run/TimedTables.lean"
python3 -B -m formal.experiments.timed_contrast --fixtures "$out/run/native/gcc/c17/inputs" --out "$out/contrast"
python3 -B -m formal.experiments.timed_contrast --replay "$out/contrast"
```

Use `--reuse-lifetime` after the lifetime kernel script in the same
tree. To run a fresh probe from the seven archived files, replace
`--origins "$out/inputs"` with `--fixtures "$out/run/native/gcc/c17/inputs"`
and select a fresh output directory. The [generator](experiments/timed_tables.py)
reconstructs the kernel certificate. The [audit](lean/TimedAudit.lean)
checks transitive dependencies of the general theorems.
