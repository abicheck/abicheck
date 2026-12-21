# Rechecking field offsets across E10 and E16

The [pilot](OFFSET_PILOT.md) checks three insertions. This campaign applies its
independent verifier to all 6,368 [E10 insertions](FRAGMENT.md) and 9,252
[E16 removals, swaps and retypes](RECORD_EDIT_FRAGMENT.md). The two existing
experiments still own their spaces, generators, Lean tables, probes and
expected findings. The campaign adds typed offset checks and stored evidence
for replay. The default abicheck gate and JSON contract remain unchanged.

## Run from the checkout

Use an editable installation with the abicheck console script, CastXML and
the requested compiler on PATH. Native collection needs Linux x86-64 LP64.
The runner compiles and executes trusted generated C. Use a fresh directory
for each run. Allow several hundred MB per compiler and time for four full
batch comparisons per compiler.

```sh
python -m formal.experiments.offset_campaign /tmp/evidence-gcc --cc gcc
python -m formal.experiments.offset_campaign /tmp/evidence-clang --cc clang
python -m formal.experiments.offset_campaign /tmp/evidence-gcc --cc gcc --replay
python -m formal.experiments.offset_campaign /tmp/evidence-clang --cc clang --replay
```

Replay requires the checkout and Python environment. It regenerates text in a
temporary directory and reads saved evidence. It never invokes the compiler,
the detector or a saved executable. Keep a trusted copy of each receipt.
Digests check drift relative to that copy. They cannot authenticate a bundle
whose evidence and receipt were both replaced.

## What a pass establishes

1. The generated pairs have the prescribed cardinality and no duplicates.
   Their set matches independent enumeration. The ordered generator checksum
   matches the Lean export. The saved sources match regenerated text.
2. Each old and new layout agrees with the export on field starts, size
   and alignment. The adapter resolves names on each side before matching.
   In particular a swap can preserve every numeric slot but change both
   field addresses. Each measured byte offset becomes a bit offset once.
3. The [verifier](../abicheck/policy/offset_verifier.py) checks all and only
   moved shared members. It checks typed owner, member, direction, unit,
   multiplicity and default decision. The result must also agree with the Lean
   class. Existing fragment checks run alongside it. E10 reads typed field names
   for additions and moves. Regenerate old E10 reports lacking field_name. E16 checks typed values and omits the
   unavailable alignment finding in the DWARF-only lane. Findings on unchanged
   controls or unknown records fail the run.
4. E10 uses the headers-plus-DWARF lane. Its [old client](experiments/offset_insert_client.py)
   allocates 64 zeroed bytes, writes 1 to the first field and calls the exported
   function with each provider. A leading insertion moves f0 beyond that write.
   Other moves are invisible to this client. E16 runs the existing two rounds
   of raw reads and typed writes with each provider. The Clang client groups
   128 cases per helper to bound compiler work. The statements run in their
   original order. Floating-point observations use strings to preserve NaN
   without nonstandard JSON numbers.
5. Batch verdicts and exit codes describe whole library pairs. A per-record
   certificate concerns the offset rule only. A record with unchanged starts
   may still have a removed or retyped field. Counts of changed clients are
   measured once per compiler, separately from counts per evidence lane.

## Inspect one result

Look up the zero-based case ID in the fragment's Lean export. For case 20
in E16, inspect the two layout entries keyed by 20 in E16/layout.json and
filter E16/compare_gcc_both.json changes by symbol s20. The client file
stores read keys as [id, round] and write keys as ["W", id, round].
The lane digest covers the ordered typed certificate projection including
empty projections. The receipt binds the exports and raw files by digest.
A failure identifies the first failed check. A partial run has no passing
receipt and must not contribute a coverage percentage.

## Scope and next checks

This is exhaustive conformance testing of the bounded spaces against the
checked-in Lean exports. It does not prove the Python implementation or
the compiler. The experiment assumes the reported build profile, generated
public declarations, ordinary disjoint fields and trusted execution. Both
versions are batches, so they do not establish standalone CLI exit codes
for every record. E16's unchanged controls cover the report only. E10 has
no separate headers-only or DWARF-only measurement here.

The next integration point is the ordinary abiforge cell runner. Before
using these checks to gate arbitrary libraries, establish identity and
exposure independently of the fixture, attach producer provenance per fact
and account separately for unsupported or missing observations.

## Recorded run

The [GCC 14.2 receipt](receipts/offset/gcc.json) and
[Clang 19.1.7 receipt](receipts/offset/clang.json) agree on the layout and
client file digests and all corresponding certificate projections. Both
bundles passed replay after extraction to another directory. Collection
used separate build, client and comparison steps during development. The
Clang E16 client was rebuilt in batches from identical generated headers.
The original monolithic Clang client compilation was stopped. The final
offline command checked all saved sources, layouts, clients and reports.

| Fragment | Distinct edits | At least one moved field | No moved shared field | Offset findings per lane | Client observed change |
|---|---:|---:|---:|---:|---:|
| E10 | 6,368 | 4,350 | 2,018 | 9,198 | 1,360 |
| E16 | 9,252 | 6,073 | 3,179 | 12,343 | 9,252 |

The 15,620 distinct edits give 68,248 case checks across two compilers and
the selected lanes. All 340 unchanged E16 controls were quiet in every lane.
E16 produced the same offset projection in all three lanes. Other findings
can legitimately differ across lanes, particularly record alignment.
