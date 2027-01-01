# Which version of a byte did the client see?

When an ordinary file changes in place, a private mapping can still
contain an earlier value. In one Linux run two mappings of the same
provider showed **(7, 31)** and **(9, 31)** with no intervening
writes between the two sets of reads. A store four bytes before the first word had
detached one page. The second word began on the next page.

This profile asks three questions with different evidence requirements.

* Given a checked ELF baseline and its ordered relocation stores, which
  file offsets still affect later reads?
* Given an ordered history of file and memory operations, what was
  observed and which action accounts for a net change?
* If there is no final probe yet, can any prefix prove that it will
  never arrive?

It covers a data observation on Linux x86-64 with 4 KiB pages.
The [previous return and refusal contracts](ORIGIN.md) still use sealed
files. The private page model is a separate extension. No source edit
classes enter the denominator here.

## From ELF to post-relocation reads

[LifetimeClosed.through_stop](lean/LifetimeClosed.lean) starts with
an accepted origin receipt. It keeps the selected images, search
and mapping evidence, ordered stores up to refusal or return, and the
syscall witness on return. For every selected DSO, the inventory entry
at the measured key equals the ELF bytes of that image. Lean constructs
a private mapping execution for that one object in an empty space using
local names. It maps offset zero, then overlays offset zero again one
page later. These operations reproduce the reservation and overlay
geometry of the supported load profile.

[LifetimePatches](lean/AbiLean/LifetimePatches.lean) projects the common
ordered eight-byte stores onto the mapped image. A store crossing a page
boundary touches both pages. Bytes outside this projection have no effect
on it. This is a projection of established writes. It grants no permission
to issue a store at an arbitrary address.

For any list of windows inside this DSO's load segments, choose every
queried address whose **virtual page** no store touched. Translate those
addresses back to file offsets, keeping an offset if any such alias
exists. [LifetimeWindows.windows_iff](lean/AbiLean/LifetimeWindows.lean)
proves equivalence of the following conditions.

1. After replacing the backing contents, every complete window read
   still agrees with the placed relocation machine.
2. The replacement contents agree with the baseline on each retained
   file offset.

All retained offsets are inside the file. The list can repeat an offset.
Its set of members is the least sufficient set of byte comparisons
for freely varying later contents. Omitting one admits a counterexample.
[The earlier footprint](lean/AbiLean/DiscoverFootprint.lean) concerned
input bytes before the stores. A neighboring byte can be important at
that earlier time and immaterial later.
[LifetimeFootprint.neighbor](lean/AbiLean/LifetimeFootprint.lean) checks
the two-alias example.

The comparison fixes file length, layout, selected definitions, completed
stores and private memory. It changes the backing **after** those stores.
It does not infer that parsing an edited file, changing a symbol during
lookup or replaying a different binding would give the same execution.

## From history to observations

[LifetimeHandles](lean/AbiLean/LifetimeHandles.lean) separates paths,
object keys, open descriptions and descriptor numbers. A fresh open gets
a new description. A duplicate shares the previous one, and a hard link
shares just the object. A mapping survives unlink, close and descriptor
reuse. Unmapping and reinstalling a page can change its backing even at
the same address.

[LifetimeRules](lean/AbiLean/LifetimeRules.lean) gives inductive rules
for each successful operation, including separate rules for a byte and
a hole. Read results are produced by the current state. The replay in
[LifetimeVM](lean/AbiLean/LifetimeVM.lean) succeeds with exactly those
results. A hole is a supervised observation, distinct from an invalid
operation and from a missing observation. Intermediate byte monitoring
is total on mapped pages. An actual byte probe must be in the file.

[LifetimeReceipt.verify_iff](lean/AbiLean/LifetimeReceipt.lean) covers
all input strings. Acceptance is equivalent to a successful parse and a
relational execution giving the claimed observations for **every**
completion of the measured bytes. Each output has a position in that
execution. [LifetimeSymbolic.substitute](lean/AbiLean/LifetimeSymbolic.lean)
proves the symbolic replay commutes with every assignment of input bytes,
including rejected histories. Every byte output is an initial file byte or
a particular write or store. Fault observations consume no value.

For fixed operations and lengths the distinct referenced variables are
necessary and sufficient when unmeasured variables can vary independently.
[LifetimeCheck.compare_iff](lean/AbiLean/LifetimeCheck.lean) also compares
two histories under a common partial assignment. Equal unknowns can cancel.
A negative comparison gives a completion with different observations and
the first possible discrepancy. An inadmissible history yields no verdict.
Changing an omitted value can change a claimed result. The old claim
need not remain acceptable.

## What counts as a change

For any two probes of the same address in an accepted history,
[LifetimeInterval.verified](lean/AbiLean/LifetimeInterval.lean) proves
that their results differ exactly when a unique last effective action
leaves a different value from the first probe. A local witness checks
the operation, pre-state, source, new value and absence of a later
effective change in the interval. The following counts are **per build**.

| Last effective action | Meaning for the monitored address | Pairs |
| --- | --- | ---: |
| Fill | Map a hole | 7 |
| Replace | Replace a mapped page with a different byte | 17 |
| Unmap | Remove the page | 5 |
| File write | Change the offset followed by a clean alias | 35 |
| Private store | Store a different byte at that address | 2 |
| **Net changes** | **All five causes** | **66** |
| Restored | At least one change and the original value at the end | 68 |
| Stable | No effective value change, even if provenance changes | 234 |
| **All comparisons** | **Every earlier and later probe at the same address** | **368** |

[LifetimeChange](lean/AbiLean/LifetimeChange.lean) proves reachability
with legal endpoint probes and necessity of all five labels under this
witness relation. It makes no minimality claim for arbitrary encodings
of causes. [LifetimeDiagnose.pair_iff](lean/AbiLean/LifetimeDiagnose.lean)
connects the executable search and the two log indices to those results.
The scripts compare Lean's forward replay with independent backward
reconstruction for every pair, including stable and restored values.
Intervals overlap. These counts are neither independent samples nor
failure frequencies for libraries.

## Two limits on measurement

[LifetimeGap](lean/AbiLean/LifetimeGap.lean) fixes the order and addresses
of eight byte writes and three groups of four probes on a clean page.
The write payloads and middle result are hidden. For **any** initial
file contents, the full endpoint file and page states, handles, and
first and last probe results can coincide while the middle little-endian
word ranges over exactly 2³² values. The observation log itself is
excluded from the snapshots. Recovering the middle word requires
at least 32 additional bits in the worst case. Four write bytes suffice.
Full logged payloads remove that ambiguity.

[LifetimeStream](lean/AbiLean/LifetimeStream.lean) treats infinite
serialized schedules. Legal finite prefixes yield one coherent execution.
For any family of allowed schedules the contract requires the next
probe of an address to occur and agree with its initial observation on
every legal schedule. Failure means that some such schedule either
remains silent at that address forever or has a changed first probe
with a unique finite witness. If the address is initially probeable,
no predicate over finite action prefixes can certify **all and only**
failing schedules in the unrestricted model. A schedule that waits
forever shares each prefix with a schedule that eventually returns the
original value. This result concerns observed prefixes. An independently
proved response deadline gives a bounded witness. There is no fairness
assumption or proof of loader progress.

## Linux cross-check

The native tests use copies of actual ELF data providers from the
[origin campaign](ORIGIN.md#linux-cross-check). The GCC and Clang
C17 and C++17 probes map these copies as data. They never execute the
archived DSOs. Each of the four runs records 198 operations, including
160 byte probes and one supervised hole. Of the byte reads, 133 used
clean backing, 25 used snapshots in detached pages and two read stored
bytes. A child with core dumps disabled checks the precise fault address
and SIGSEGV with SEGV_MAPERR. A later mapping reuses that address and
the two words temporarily come from different file objects.

For each typed history the generated Lean certificate recomputes all
161 sources in the kernel. The entire output requires 20 initial bytes
and nine recorded input bytes in the independent byte measurement model.
The old file contributes 11 bytes and the new file nine. The certificate embeds both complete 13,088-byte ELF
files and the four literal logs. The kernel checks parsing against
the proposed typed rows, the table against the complete images, and
acceptance of each literal input. The command line checker separately
reads the files on disk. Associating the embedded literals with the
original captures is an external step. Negative controls exercise altered inputs and missing operations.
The GCC C17 run includes 12 rejected controls and two accepted changes
to data that cannot affect any observed result.

A separate transient experiment uses one clean mapping covering the
queried offsets. It omits the unused reservation page and normalizes
the address and descriptor for replay. Each of four old files gives
four trials, with intermediate words 0, 7, 0xffffffff and 0xa13c7902.
All have endpoint word 7 and restore every file byte. This tests the
construction at 16 points. The 2³² range follows from the theorem.

## Trust boundary

The checker validates consistency of the submitted history. Completeness
of capture, object identity, syscall outcomes, timing, original bytes,
and the absence of unrecorded writes remain external. In particular a
consistent log can omit operations that leave all observations unchanged.
The Linux page model assumes clean private mappings see intervening file
writes and private stores detach whole pages. Visibility of later file
changes in MAP_PRIVATE is unspecified by POSIX. The experiments test the
assumption on this host. They supply no general kernel refinement theorem.

Fixed lengths, aligned whole pages, successful serialized operations and
in-file byte accesses exclude truncation, partial last-page padding,
SIGBUS, protection faults, races, failed opens, arbitrary hardware effects
and recovery in a faulting process. A map records a successful placement.
The model does not predict address allocation or every flag check.
[Repeated local opens](TIMED.md) extend the experiment to two actual
readers with serialized changes of an ordinary provider. General dynamic
linking, translation from arbitrary C/C++ source and the effects of
unseen loader instructions remain open.

## Reproduce

Use Lean 4.15.0. For native runs follow the
[origin prerequisites](ORIGIN.md#reproduce), including Python with
pyelftools, Linux x86-64, GCC, Clang and 4 KiB pages. From the repository
root use fresh directories. The two origin commands provide the fixtures.

```sh
bash formal/experiments/lifetime_kernel.sh
out=$(mktemp -d)
mkdir "$out/inputs"
for cc in gcc clang; do
  python3 -B -m formal.experiments.origin_native --compiler "$cc" --out "$out/inputs/$cc"
done
bash formal/experiments/lifetime_replay.sh "$out/run" --origins "$out/inputs"
bash formal/experiments/lifetime_replay.sh "$out/check" --replay "$out/run/native" "$out/run/checked.json"
cmp "$out/check/diagnoses.json" "$out/run/diagnoses.json"
cmp "$out/check/LifetimeTables.lean" "$out/run/LifetimeTables.lean"
```

After the origin kernel script in the same tree, use
`bash formal/experiments/lifetime_kernel.sh --reuse-origin`.
Saved replay needs no execution of archived binaries. Fresh captures
can differ in address-dependent hashes.
