# Rechecking compatibility claims

This extends the [offset pilot](OFFSET_PILOT.md). The useful separation from
[Rattle](https://github.com/anthropics/rattle/tree/main/rattle/bootstrap/recheck)
is between the producer, its explicit premises and a smaller checker. We use
the existing Lean exports and native fixtures. No Rattle runtime is needed.

For other finding kinds see [claim verification](CLAIM_VERIFICATION.md).

## Public field starts

From an editable installation on x86-64 Linux with GCC, CastXML and DWARF,
run the following command on trusted inputs.

```sh
python -m scripts.check_record_assurance rec old/lib.so old/rec.h new/lib.so new/rec.h
```

The JSON sidecar separates the default release verdict from the claim about
the bit offset of every old field. Exit 0 means a supported conclusion
(`broken` or `preserved`), 2 means `unknown` or `conflict`. Extraction errors
such as unreadable files fail the command. Keep using the normal release gate.

The record checker returns the [trust object](RECORD_TRUST.md) even for an
unknown result. An ABIForge cell that lacks symmetric C headers skips that
checker and emits its own unknown result with a reason and no trust object.

The [workflow](../abicheck/workflows/record_assurance.py) hashes each header
and ELF before and after acquisition, checks the target, looks for a common
exported C function exposing a pointer and requires a unique definition in
the public header. It compares header-only CastXML data with DWARF without
using DWARF backfill as the header observation. It checks sizes and disjoint
member bounds, then validates the complete directed projection and actual
default decisions from compare. Unsupported shapes such as bitfields and
ambiguous DWARF cannot establish preservation. A missing old field leaves a
gap. A witnessed move suffices for a break. A contradiction blocks a positive
conclusion even when a client happens to work.

A preserved result still allows changes to types, alignment, total size,
array stride, calling convention, ownership and behavior. For example,
`struct_append_field` on `c_core` preserves all old starts and breaks the ABI.
The caller assumes stable names, matching build context and SysV LP64.
The producer does not authenticate compiler provenance, track every included
header or prove that a particular downstream program reads the field.

## Operators and composition

`run_cell` now checks the operator before building. The required roles bound
permitted writes. A declared touch must change text unless flags change.
An edit with no effect on roles, flags or evidence is invalid. Inspect
`CellResult.edit_contract` together with the existing expectation, findings,
consumer observations and reconciliation. Skipped cells have no certificate.
For a second extraction request
`CellContext.at(root, assurance_record="rec")` and read
`CellResult.record_assurance`. This checks the default policy in its own
C header context. It does not override the configured judgement.

[compose_edits](../abiforge/model/edit_contract.py) threads each new role
map, flags and evidence into the next operator. It records overwrites and
restoration of the initial value separately. Check the final build to learn
the ABI effect. Disjoint source writes can interact through padding. The
model covers source and configuration preconditions, not tool availability
or semantic applicability of arbitrary C transformations.

[Lean](lean/AbiLean/Assurance.lean) proves an exact multiplicity criterion,
soundness under evidence correctness and unique names, acceptance of the
canonical complete projection, unchanged known offsets on empty accepted
output, and preservation through composition given both intermediate
preconditions. The proof starts **after** matching, validation and exposure.
It does not verify the Python implementation or parsers.

```sh
(cd formal/lean && lake build AbiLean.Assurance)
python -m pytest -o addopts='' -q tests/test_compatibility_assurance.py
```

## Individual certificates

Use fresh output directories. Collection runs repository-generated programs.
The first command can use `--limit 8` for a sample. E10 and E16 use the
[full offset campaign](OFFSET_CAMPAIGN.md) and require typed E10 reports.

```sh
python -m formal.experiments.native_evidence /tmp/native E13 --cc gcc
python -m formal.experiments.assurance /tmp/E13 --native /tmp/native
cp /tmp/E13/index.json /tmp/trusted.json
python -m formal.experiments.assurance /tmp/E13 --index /tmp/trusted.json --case E13/0/both
python -m formal.experiments.assurance /tmp/E13 --index /tmp/trusted.json --replay --fragment E13 --collection /tmp/native
python -m formal.experiments.offset_campaign /tmp/offsets --cc gcc
python -m formal.experiments.assurance /tmp/E10 --offset /tmp/offsets --fragment E10 --cc gcc
```

Retain the original index independently. Its SHA-256 binds case identities,
lengths, byte positions and digests. A case carries the compiler profile,
a digest of the sorted filename-to-SHA-256 map of the collection directory,
a model fingerprint, observations and conclusions. Replay validates the
record and recomputes the conclusion from the checked-out model. Full
replay also checks contiguous coverage of the file. Neither a replacement
index nor a self-consistent forgery is authenticated. Trust the collection
job and protect the original index. Full offset client traces and unchanged
controls belong to the campaign receipt, outside the single-field projection.

### Reference run

[Digests and counts](receipts/assurance.json) describe this run. Each row
counts certificates per compiler. The PR checks samples. The scheduled and
manual [workflow](../.github/workflows/compatibility-assurance.yml) collects
full GCC and Clang campaigns and keeps their artifacts for seven days.

| Model | Cases per compiler | Local compilers | Observation |
|---|---:|---|---|
| E10 | 6,368 | GCC and Clang | Insertion, typed findings and offsets |
| E16 | 27,756 | GCC and Clang | 9,252 edits across three evidence lanes |
| E12 | 11,372 | GCC and Clang | Enum values, representation and report projection |
| E13 | 2,160 | GCC and Clang | Parameter transport and findings |
| E14 | 1,176 | GCC and Clang | Argument and result transport and findings |
| E14b | 1,190 | GCC and Clang | Struct return, 12 intact calls, 1,178 disrupted |
| E15 | 3,506 | G++ and Clang++ | Member calls including implicit this, 412 intact, 3,094 disrupted |

These reference digests predate typed E13 and the E15 detector lane. Regenerate
E13 evidence with compare schema 7.16 or later. Positions are zero-based.
E14b records the detector's transport answer. New E15 collections use
`both`, matching each actual C++ header/DSO snapshot by its frozen asm label
against the production call classifier, the old caller and the model.
The older `execution` lane carries no detector evidence. A fixed label tests
call transport in isolation. It cannot establish loader or source compatibility.

### Collection identity and completeness

Replay requires an independent expected fragment and compiler (GCC by
default). It checks all ordinals, all three E16 lanes and a single producer
profile. A prefix sample must declare its exact length with `--limit`.
Old execution-only E15 cases support individual replay only. Full replay
requires both observations. Keep the trusted index outside the writable
bundle. The case index authenticates bytes only to the extent you trust
that copy.

New collections write `collection.json` with compiler and checker identities,
actual build arguments, Python distribution versions, revision, Python
source digest and flat artifact inventory. The manifest is bound to each
case. Use `--replay --collection DIR` to check the raw artifacts offline.
When supplied, the collection must reproduce each indexed observation, report,
compiler profile and conclusion, even for a newly issued index. Records may
be reordered. E13 requires a pair of measured values per new parameter,
including inserted ones. This check trusts the collected inputs themselves.
Single-case replay (`--case`) checks the indexed certificate only and rejects
`--collection`. Omit the directory for semantic replay without original files.
Paths and installed package names are included. Review before sharing.
The manifest records direct inputs and does not attest the host, compiler
internals, transitive system headers or the truthfulness of collection.

### Finding an E10 counterexample

Run `python -m formal.experiments.counterexamples /tmp/offsets/E10 /tmp/failures --cc gcc`
even when issuance stopped on a disagreement. An empty scan exits 0.
A discrepancy exits 1 and saves counts and the smallest observed case per
failure class, ordered by field count, sum of member widths and ordinal.
The witness carries the original report, model, measured layouts and old
client observations. Missing, extra, duplicate and wrongly attributed offset
claims are distinct from bad evidence and a failed control.

Run `python -m pytest /tmp/failures/case_0` from the checkout to rebuild
one case against the current checker. The generated test constructs its
inputs from the checked-in table. A passing isolated test means the failure
did not recur in isolation. Keep the original batch for context-dependent
discrepancies. This minimum ranges over the recorded E10 domain only.

### Ordered record edits

Run `python -m formal.experiments.edit_pairs /tmp/pairs --cc gcc` on Linux
SysV LP64. The 20 rows consist of a control, four singles and every ordered
pair except duplicate insertion. The abiforge operators swap the first two
slots, toggle packing, widen or restore the first named field, and insert a
byte after the first slot. The operator context uses C11 with no flag edits.

[EditPairs.lean](lean/AbiLean/EditPairs.lean) computes aligned field starts
and strides, proves swap cancellation and shows why comparing addresses at
indices zero and one suffices for any affine array address. The compiler
measures both old fields, alignment and sizeof. A single old client object
observes bytes at both original addresses of b after either provider writes
its markers in ample allocated storage. A matching byte alone cannot prove
an unchanged address. The offset verifier independently checks the typed
findings for a and b. The model excludes unions, bitfields and virtual bases.

### Register rollback at the SysV boundary

Run `python -m abiforge.run.aggregate_boundary /tmp/boundary --cc clang --opt 2`
on Linux x86-64. Each run covers 18 pairs with 4, 5 or 6 leading INTEGER
arguments, with and without a hidden structure-result address. The payload
is a pointer and count, or a double and count after zero or eight SSE
arguments. The last integer is a sentinel. The new function groups the
payload into an aligned 16-byte struct. SysV allocates the whole struct
on the stack when either required register bank is exhausted and leaves
unused registers available to later arguments.

One client object passes actual function addresses to assembly wrappers.
They call indirectly with a distinct address into the same byte pool in
each register and stack slot. The callee copies bits without dereferencing
the marker or doing floating arithmetic. A separate buffer receives the
hidden result. This observes the callee's slot selection, independently of
C calls through incompatible prototypes. Clang additionally checks LLVM
`byval` and `sret` lowering. GCC uses native observations only.

The model predicts different slots for 8 of 18 pairs. The CLI must detect
a changed parameter list for **all** 18. Neither equality of marker triples
nor successful symbol resolution proves call or source compatibility.
These tests exclude variadics, nontrivial C++ objects, unaligned aggregates,
other architectures and other calling conventions. The model is executable
and empirically checked, without a formal proof of the platform ABI.
