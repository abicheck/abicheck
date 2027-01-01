# Which library supplies each read?

In `splitDifferent`, both pointers select offset **12284**. The first
reader returns 7 and the second returns 13. This would be impossible
for two reads of the same four bytes in the [shared reads model](SHARED_READS.md).
Here the first pointer belongs to an earlier provider and the second
belongs to the required library. Equal offsets denote different addresses.

The Linux x86-64 client still calls `read_a` and then `read_b`. It exits
with `(16 * x + y) % 256` for the two unsigned 32-bit results. The client
and both readers stay fixed. Two separate decisions affect the result.

1. Directory order chooses a file for the required `libshared.so.1`.
2. After dependency and version checks, each versioned pointer request
   takes its first matching definition. An optional earlier provider,
   `libbefore.so.1` in the fixtures, can supply either, both or neither.

| Fixture | Required file or earlier definition | Open-page result |
| --- | --- | --- |
| `forward` | The first directory contains the equal-offset owner | (7, 7), exit 119 |
| `reversed` | The same two directories in reverse order select the disjoint owner | (7, 11), exit 123 |
| `wrongFirst` | The first file lacks the required version, the later file has it | Version failure |
| `cannotVersion` | An earlier provider has both matching definitions, the required file lacks the version | Version failure |
| `rescueBoth` | The required file has the version but lacks both names, the earlier provider supplies both | (8, 251), exit 123 |
| `splitSlot` | The earlier provider supplies only the first pointer | (7, 7), exit 119 |
| `splitDifferent` | The required file now supplies a different word at the same offset | (7, 13), exit 125 |

The exit alone hides the change from `reversed` to `rescueBoth`.
Even the pair of returned words hides the change of provider from
`forward` to `splitSlot`.

## Search and admissible inputs

[OwnerPath](lean/AbiLean/OwnerPath.lean) models a frozen list of
directory identifiers and two finite maps. A directory and a basename
identify an object number. The object number identifies a byte array.
Each map uses the first entry with the matching key. Different names or
directories can point to the same object. A missing entry or missing
object counts as a miss.

`select_iff` proves that the chosen directory has a file and every
earlier directory misses the basename, or that all directories miss.
Any file contents stop this search. With a valid host and earlier
provider, absence gives a dependency failure. An unsupported first
file gives no verdict. Once a file is selected, failed version checks
stop before symbol lookup. A missing symbol also ends the run. Neither
failure restarts directory search. Later files can contain arbitrary
bytes.

[OwnerFiles](lean/AbiLean/OwnerFiles.lean) decodes the selected inputs.
The host uses the [AliasFiles](lean/AbiLean/AliasFiles.lean) grammar
for one ELF64 little-endian AMD64 ET_EXEC and two fixed PIC readers.
Both readers require the same named library and version. The required
file's basename and SONAME must match the demand. The optional earlier
leaf is supplied separately, already in scope. Its basename must equal
its SONAME, distinct from the required library and the two readers.

Both data DSOs use [PageImage](lean/AbiLean/PageImage.lean) and
[AliasTables](lean/AbiLean/AliasTables.lean). Each leaf has no imports,
two strong versioned pointer objects at offsets 8192 and 8200, and two
RELATIVE records. Each addend selects four writable mapped bytes
starting at 8208 through 16380 inclusive. These can include zero-filled
bytes. The profile allows renamed exports, forbids matching the opposite
pointer request and excludes collisions with the readers' function names.
The fixtures request `slot` and `peer` at version `TAG_1.0`.

## From chosen files to instructions

[OwnerModel](lean/AbiLean/OwnerModel.lean) returns an event and an
optional route. The route identifies the winning provider for each
request in call order and both operand offsets in their respective
images. A failed load or binding has no route. A fault retains the route,
the call, instruction offset, denied address relative to its provider,
byte index and reason. A second-call fault also retains the first word.

| Step | Checked statement |
| --- | --- |
| Admission | [OwnerLink.admitted_iff](lean/AbiLean/OwnerLink.lean) checks the required library's version independently of earlier definitions. An earlier provider cannot make up for an absent required file. |
| Lookup | `ready_iff`, `peer_iff` and `slot_iff` use the ordered scope and a resolved prefix of requests. Eager binding resolves `peer` before `slot`, then both function imports. A wrong-version definition in the earlier leaf is skipped. If both names remain missing, `peer` fails first. |
| Installation | [OwnerInstall.install_iff](lean/AbiLean/OwnerInstall.lean) derives eight disjoint writes with both leaves present. Each leaf relocates both pointers even if it supplies neither winning definition. Two GLOB_DAT writes select the winning slots and two JUMP_SLOT writes select the readers. [OwnerPlacement](lean/AbiLean/OwnerPlacement.lean) keeps image ranges separate and page aligned below 2⁴⁷. |
| Execution | [OwnerCPU.observed_iff](lean/AbiLean/OwnerCPU.lean) connects the installed memory and machine execution to the selected values and page policy. `no_divergence` excludes an infinite execution for this instruction profile. [OwnerDual](lean/AbiLean/OwnerDual.lean) joins this proof to admission, lookup and installation. |
| Single provider | [OwnerSingle.single_iff](lean/AbiLean/OwnerSingle.lean) attaches the required provider's route to the existing six-write, single-owner execution. The extra address range is reserved but unused. |

The page policy applies after binding. Each of the two ranges
`[8192, 12288)` and `[12288, 16384)` can be readable, protected or
unmapped. Corresponding ranges in both leaves share one policy for
the entire pair of calls. The model has no intermediate state where
only one provider has acquired its new permissions. Denying the slot
page stops the first pointer load at `read_a+7`. Otherwise the first
denied operand byte stops the corresponding reader at offset 10.

[OwnerCertificate.projection](lean/AbiLean/OwnerCertificate.lean)
proves both directions between the inspector and a search followed by
a loader refusal or machine execution. At every permitted placement
and mode, `coverage` equates membership in the declared input domain
with existence of a unique report. `placement` shows that changing
permitted load addresses preserves that report. `row_iff` covers any
ordered list of policies on the same search and earlier provider.

## Which loss does a witness explain?

Start with a successful old execution. For any admitted replacement
and a fixed mode and placement, [OwnerLoss.pair_loss and exit_loss](lean/AbiLean/OwnerLoss.lean)
give two equivalences. Loss of the old pair is equivalent to the
existence of a unique first witness in a catalog of 30. Loss of the
old successful exit uses a catalog of 23. A changed route by itself
violates neither contract. The catalogs retain the [single-provider
witness meanings](SHARED_READS.md). [OwnerMinimum](lean/OwnerMinimum.lean)
embeds that experiment in directory searches on the same pinned host,
so dropping any witness misses a real case in this model.

[OwnerOrigin.sources](lean/AbiLean/OwnerOrigin.lean) recovers the two
winning images from a successful execution. For two successful runs,
[OwnerLocal.fields](lean/AbiLean/OwnerLocal.lean) equates a changed-word
diagnosis to the first unequal byte in the corresponding mapped words.
A diagnosis in the second word also proves equality of all four bytes
in the first. If the new run failed earlier, the first failure is the
observation. Nothing follows about unread bytes.

## When can the two words vary independently?

[OwnerJoint.byte_iff](lean/AbiLean/OwnerJoint.lean) proves that two
operand bytes have the same virtual address exactly when they belong
to the same provider and have equal offsets. For one winning image,
the encodings must agree at every shared byte. With different winners,
each value need only fit 32 bits. `necessary` applies to a successful
pair in any mode, including reads of zero-filled memory.

For the converse, `realized_iff` requires a linked pair of editable
files. In each file both operand ranges must be file-backed beyond
the metadata cut certified by [AliasEdit](lean/AbiLean/AliasEdit.lean).
The replacements preserve the library definitions, pointer targets and
winners. With open pages they work for every permitted placement and
every order of the physical writes after successful lookup.

| Fixed route and offsets | Distinct attainable pairs by `exact_count` |
| --- | ---: |
| Same provider, offsets at distance `d` | 2^(8 × (4 + min(4, d))) |
| Different providers, any allowed offsets | 2⁶⁴ |

In particular, equal offsets give 2³² possibilities in one image and
2⁶⁴ in two images. These counts vary the file contents. A fixed set
of files generally produces far fewer outcomes.

## Directory orders and policy probes

[OwnerSearch](lean/AbiLean/OwnerSearch.lean) keeps a single directory
order across every mode in a row. Under permutations, every hit can
win by moving it to the front. Absence is possible only when there is
no hit. For `n` entries, at most `max(1, n)` orders suffice to exhibit
all distinct rows. `exchange` proves that any two distinct possible
rows on an admitted host can be reproduced by swapping the first two
directories with a common suffix.

[OwnerProbes](lean/AbiLean/OwnerProbes.lean) distinguishes two ways
to infer the full table of results for a fixed order.

* With the **route**, a single open-page report suffices. Both offsets
  identify any page crossing. `reconstruct` computes all other reports.
* With **events alone**, open both pages and then protect just the
  last page. `recover` uses [AliasProbes.predict](lean/AbiLean/AliasProbes.lean)
  to reconstruct all nine policies. `includes_iff` tests whether every
  old event remains possible under some new policy. Open events must
  agree. If protecting the last page changed the old event, the
  protected events must agree too.

`minimum_full` and `minimum` prove that one and two probes respectively
are necessary over the abstract family of report tables in `Shape`.
The lower bounds concern inference by agreement on fixed lists of
modes. They do not require every concrete inventory to exhibit all
table shapes. An unsupported input retains a separate `none` marker.

For any fixed inventory, `exact_minimum` gives the smallest number of
representative directory orders. Count distinct open reports when the
route is visible, or distinct pairs of open and protected events when
it is hidden. `rows_iff` and `event_rows_iff` reduce inclusion of whole
tables across deployments to inclusion of those finite sets. Each old
order needs **one** new order that matches in all modes together.

## What the pinned files establish

[OwnerRealized](lean/OwnerRealized.lean) instantiates the general
results with the ELF literals in [OwnerWitness](lean/OwnerWitness.lean).

* `split_values` realizes (7, 13) at equal offsets and rules that pair
  out for a shared address. `sharp` proves the 2³² and 2⁶⁴ bounds are
  exact for two editable examples at offset 12284.
* `compensated` gives a byte witness for the loss of (7, 11) when the
  new pair is (8, 251). The exit is still 123, so no exit witness exists.
* `no_detector` rules out **any** predicate of the full nine-mode event
  table deciding whether the two addresses coincide, even on this host.
  The deployments in `collision` give identical events in every mode.
  Both return (7, 7) with open pages. Only one shares the address.

[OwnerMinimum.probe_minimum](lean/OwnerMinimum.lean) also establishes
the two-probe lower bound on the pinned host with routes hidden. This
is a bound for distinguishing event tables, a different question from
recovering the route. An event includes more information than the exit
code that an ordinary parent process can observe.

## Reproduce

From the repository root with Lean 4.15.0, run the kernel checks.

```sh
bash formal/experiments/owner_kernel.sh
```

For fresh native runs use Linux x86-64 with 4096-byte pages, glibc,
GNU ld.bfd, Python with pyelftools and matching C and C++ drivers.
Use separate output directories.

```sh
bash formal/experiments/owner_replay.sh "$(mktemp -d)" gcc
bash formal/experiments/owner_replay.sh "$(mktemp -d)" clang
```

[owner_reads](experiments/owner_reads.py) runs 24 deployments per
compiler and language. The frozen client and a separate two-word
probe run with normal permissions. Loader logs check search order,
loaded objects, version requests, bindings and the first failure.
For successful links a separate observer follows the relocated GOT
entries and both pointers. It checks the owning images and offsets
before changing permissions, records each completed return and captures
the signal details on a fault.

Across C17 and C++17 with GCC 14.2 and Clang 19.1, glibc 2.41 and
binutils 2.44, 56 of 96 deployments linked. Five observer runs per
linked deployment gave **120 pairs of returns, 112 first-call faults
and 48 second-call faults**. The 40 pre-call failures account for
200 further mode predictions. No policy probe ran on those failures.

[owner_compare](experiments/owner_compare.py) compares recorded routes
and the five events per case against [OwnerInspect](lean/OwnerInspect.lean).
[owner_witness](experiments/owner_witness.py) generates Lean literals
and kernel checks from the ELF files and native receipts. The native
comparison and generated checks use the same deployments.
[AliasJson](lean/AbiLean/AliasJson.lean) formats command-line reports.
The kernel checks the byte literals and propositions directly. It does
not certify JSON formatting, receipt collection or file provenance.

## Which tables can be read again?

The [live relocation extension](LIVE_RELOCATION.md) re-reads dynamic
tags, version and symbol records, strings, hash tables and RELA from
the current memory. It establishes the conditions under which this
profile's report still applies. In `partialPeer`, the right reader
binds to the earlier provider. Relocation of the left reader then fails
before the earlier provider's own pointers have been installed.

## Trust and limits

The search is a closed, flat snapshot. The native harness supplies
ordered directories and optionally a single distinct DSO via
`LD_PRELOAD` to its own processes. The proof assumes the earlier
leaf is already present. General preload processing, path expansion,
cache and hardware-capability directories, symlinks, identity-based
loader reuse, permission errors, concurrent changes and retries of
malformed files lie outside the model.

The ELF profiles, eager lookup schedule and instruction sequences
are fixed. Metadata is read before relocation. Independence of write
order applies to a resolved plan. This snapshot proof leaves open
interference with later metadata reads, weak definitions, lazy binding, IFUNC,
TLS, constructors, signals with recovery or independent changes to
the two mappings. The native observer and loader traces supply
external evidence about glibc, CPU and kernel behavior.

The C++17 readers use C linkage. The proofs start from file bytes.
They neither verify compiler translation of arbitrary C or C++ nor
characterize source API compatibility. The counts above measure
specific observations within this profile and give no percentage of
all ABI or API changes.
