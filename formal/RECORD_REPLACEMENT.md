# How a header change reaches a frozen call

The application owns an initialized record. A versioned shared library
receives a pointer and returns a field. Two releases each work with
their own library. What will happen when the **old executable** loads the
**new library**? The theorem derives the mixed run from the two matched
builds. It takes neither a successful cross-version binding nor the
mixed return value as an input.

For the reverse direction see the [DSO-owned object proof](EXPORTED_OBJECT.md).
There the frozen executable supplies the offset and the new library
supplies the bytes and the size limit.

## A counterexample in both directions

```c
struct Inner { int x; };
struct Pair { struct Inner inner; int y; };
static const struct Pair pair = { { 7 }, 11 };
#define LOCAL
```

The source expression is `pair.inner.x`. The library implements
`int read_tag(const struct Pair *p) { return p->inner.x; }`.
The old executable passes a pointer to the eight bytes containing
7 followed by 11.

* Move `y` to the front and change the initializer to
  `{ 11, { 7 } }`. A rebuild still returns 7. The replacement now
  reads at byte offset 4 from the old pointer and returns 11.
* Keep the original declaration order and initialize both integers to
  11. The rebuilt program returns 11. The frozen client still supplies
  the original bytes and returns 7.
* Start with two 11s and move the field. The displacement changes, but
  both reads still return 11. Another initial state can expose the move.

[RecordLoss.masked](lean/AbiLean/RecordLoss.lean) proves the last
condition is exact in the two-word profile when the loader succeeds.
A moved index preserves this caller's result if and only if its two old
integers are equal.

## What is quantified

An input contains the direct-read source client, the dependency filename,
and two triples of header, executable and shared object bytes.
[RecordAgreement.Linked](lean/AbiLean/RecordAgreement.lean) describes each
triple independently. It requires the [restricted grammar](HEADER_SOURCE.md),
a visible declared object, valid initialization, representable sizes for
all declared types, successful binding in the matched pair and a supported
call shape. The object in the executable must be the in-order store of the
visible source value. The library displacement must equal the named path's
byte offset in sequential LP64 layout. These last two conditions are
checked on each artifact. They do not require trust in the compiler to
have generated a particular displacement or data constant.

The caller passes the address in RDI. In the
[versioned DSO model](lean/AbiLean/DsoCertificate.lean), DT_NEEDED,
the single supplied filename, version and symbol tables, one eager
JUMP_SLOT, PLT, GOT, CALL, MOV, RET and the exit sequence are checked.
The mixed pair keeps the old executable bytes, including its PLT, GOT
location and initial data. It takes its version, symbol and code from
the new provider. The supported executable shape fixes the object size
at eight bytes. The alignment proof then forces index 0 or 1.

| Question | Kernel result |
| --- | --- |
| Did the admission algorithm miss a supported input? | [RecordAgreement.accepted](lean/AbiLean/RecordAgreement.lean) proves both directions between the independent judgment and a successful report. An unsupported pair has no verdict. |
| Why does flattening give the declared layout? | [RecordLP64](lean/AbiLean/RecordLP64.lean) derives descriptors with the general align-up, maximum-alignment and tail-padding rules. For these recursively all-int, nonempty types there is no padding. Size is four times the leaf count and alignment is four. `offset_iff` proves exact agreement for nested paths. |
| Which bytes hold the requested integer? | [RecordTree.typed](lean/AbiLean/RecordTree.lean) ties lookup to the actual declaration. [RecordSource.Source.read](lean/AbiLean/RecordSource.lean) and [RecordBytes](lean/AbiLean/RecordBytes.lean) prove the little-endian load at that offset. These results apply beyond the two-word executable profile. |
| Can the separately checked builds be combined? | [RecordLink.cross](lean/AbiLean/RecordLink.lean) derives an outcome for the mixed pair. Version mismatch precedes name mismatch. Otherwise `mix_shape` constructs the new instruction path using the old window. |
| What if the two headers agree on the result? | [RecordBuild.Checks.rebuilt and frozen](lean/AbiLean/RecordBuild.lean) distinguish a successful rebuild from the frozen load at the new index. `Holds` requires the EAX result after RET for every admitted load bias and initial DI and AX. |
| Is the classification exact? | [RecordPolicy](lean/AbiLean/RecordPolicy.lean) proves both observation inclusions on four axes. [RecordAgreement.complete](lean/AbiLean/RecordAgreement.lean) equates failure under any selected channels and directions to a local witness in the four-label list. Generated `RecordTables.all_causes` realizes every label on byte inputs. |

The source axis observes successful translation. Both matched builds
must have a valid read, so this axis always passes here. The wider
[header-only checker](HEADER_SOURCE.md) handles source refusals. Binary
availability can be lost through the version or symbol. The frozen
result can also be lost through a changed displacement selecting a
different value. Rebuilt behavior can lose the original integer.
Different axes may fail on the same input. A missing file is impossible
in this two-installed-build model. Actual absence belongs to the
[broader search contract](DSO_SCOPE.md). Execution in this profile is
finite and deterministic. The [general theorem](COVERAGE_BOUNDARY.md)
has separate requirements for nondeterminism and divergence.

## How many initialized records distinguish all positions?

For a fixed declaration, choose initializers before learning which pair
of positions must be distinguished. The reader accesses one in-bounds
integer. At width `w` with `k` tests, the exact conditions are

| Observation | A complete suite exists exactly when |
| --- | --- |
| Full nonnegative 31-bit value | `w ≤ (2^31)^k` |
| Process exit byte | `w ≤ 256^k` |

Each position gets its index written in the observation's radix, one
digit per initialization. Conversely, two positions with the same vector
of observations cannot be distinguished. [RecordFamily](lean/AbiLean/RecordFamily.lean)
realizes each vector by type-correct positional initializer trees.
At 300 leaves one full-value run or two status runs suffice. To compare
one known baseline position to every other position, a single marker
at that position suffices even for status alone.

With the explicit object limit `PTRDIFF_MAX = 2^63 - 1`, the sharp
worst-case budgets over all such declarations are **two** and **eight**
respectively. The suite varies by type. [RecordSizeControls](lean/RecordSizeControls.lean)
exhibits 61 successive type definitions ending at 2^60 leaves. One more
doubling exceeds the limit even if the type is unused. These bounds
describe mathematical initializer trees and position observations. They
make no claim that a machine can allocate the largest record, that a
single set of clients covers all headers, or that eight tests suffice
for arbitrary ABI changes.

## Native evidence

[The native experiment](experiments/record_native.py) ran the following
cases with GCC 14 and Clang 19 in C17 and C++17. W is 2128394759.

| Case | Old matched | Old executable, new library | Rebuilt |
| --- | ---: | ---: | ---: |
| Unchanged | 7 | 7 | 7 |
| Reorder | 7 | 11 | 7 |
| Initializer only | 7 | 7 | 11 |
| Both | 7 | 11 | W |
| Equal neighbors | 11 | 11 | 11 |
| Reverse reorder | 7 | 11 | 7 |
| Wide initial value | W | W | 7 |
| Wide value and reorder | W | 7 | W |
| Different version | 7 | Refused | 7 |
| Different external name | 7 | Refused | 7 |

The first eight rows reuse 13 executable/provider combinations per build,
52 runs in total. The harness also ran 24 direct source clients and 24
independent layout probes. All four toolchains emitted the same selected
data and instruction bytes. Five executable images and two libraries
sufficed for those cases. The last two rows are separate
[metadata controls](experiments/record_denials.py) on the common first
fixture. The packer changes import and export records together in the
new release. The changed name is simulated at the ELF layer.

The startup code passes EAX to Linux exit. The harness records the
argument with strace and the status seen by the parent. W and 7 both
give status 7. Using status alone would miss the frozen loss in the
eighth row. The direct C or C++ source program exposes only its status.
A separate helper prints the full integer and offsets.

## Reproduce

Use Lean 4.15.0 and Python 3.11+ from the repository root. The kernel
check needs no C compiler. Fresh execution requires Linux x86-64, glibc,
4 KiB pages, GCC, G++, Clang, Clang++, GNU objcopy, strace and permission
to trace the child process.

```sh
bash formal/experiments/record_kernel.sh
dir=$(mktemp -d)
bash formal/experiments/record_replay.sh "$dir/run"
bash formal/experiments/record_replay.sh "$dir/verified" --replay "$dir/run"
cmp "$dir/run/RecordTables.lean" "$dir/verified/RecordTables.lean"
```

The [generator](experiments/record_tables.py) embeds literal bytes and
checks each matched pair with `decide +kernel`. It derives the mixed
result by theorem. Negative controls swap well-formed files that violate
the data or displacement condition. Archived replay revalidates inputs
and logs without executing saved images.

## Remaining trust

The direct-read client and header are parsed in Lean. Separate adapter
translation units emit the record and the pointer reader. A small packer
supplies the ELF metadata and startup code. The proof checks relations
on the resulting artifacts. It does not prove adapter provenance,
preprocessor or compiler conformance, correctness of arbitrary linker
outputs, or equivalence of arbitrary C++ class definitions. The mixed
test uses binary semantics. No claim of defined mixed-type C or C++
execution follows. I/O, capture, loader and processor conformance to
the modeled rules remain external. The object-size guard leaves compiler
resource limits, real address-space availability and build environment
outside the theorem. The [plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#joining-source-and-frozen-binary-observations)
tracks the next obligations.
