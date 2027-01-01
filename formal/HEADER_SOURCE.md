# Direct field reads from source bytes

For a fixed old header, Lean constructs a finite list of client **files**.
For every supported replacement, preserving all those clients is equivalent
to preserving every old-valid client in this grammar. Choose either
successful translation or equality of the returned integer. No single
finite list chosen before seeing the old header works for every header.

This is the source and rebuilt-behavior instance of the
[general contract](COVERAGE_BOUNDARY.md). The [unchanged binary client](TIMED.md)
has different observations. A compiled client can keep a constant from
its old header even when rebuilding the same source would change it.

## A client that misses a change

Consider this old `config.h`.

```c
struct Point { int x; int y; };
struct Pair { struct Point left; struct Point right; };
static const struct Pair pair = { { 1, 2 }, { 3, 37 } };
#define LOCAL
```

Change the 2 to 222. The original client still returns 37.

```c
#include "config.h"
int main(void) { LOCAL return pair.right.y; }
```

| Generated expression | Old | Replacement |
| --- | ---: | ---: |
| `pair.left.x` | 1 | 1 |
| `pair.left.y` | 2 | 222 |
| `pair.right.x` | 3 | 3 |
| `pair.right.y` | 37 | 37 |

The [certificate generator](experiments/header_tables.py) supplies the
literal bytes. Lean checks that the four measured clients equal the list
it generated from the old header. `HeaderTables.sibling_all_clients` then
proves universal source preservation for this pair and refutes universal
value preservation. The same two statements would not follow from the
one original read.

## Which files count?

* Both headers must end in LF. The lexer takes ASCII words, punctuation,
  spaces, tabs and LF. The last line is the sole directive, `#define LOCAL`,
  either empty or containing one initialized local `const` declaration.
* Zero or more named struct definitions precede an optional initialized
  global `static const` object. Fields are `int` or earlier complete structs.
  Definitions have distinct tags and nonempty lists of uniquely named fields.
  Aggregate initialization is positional with one explicit brace level per
  record, no omitted members and decimal integers from 0 to 2147483647.
* Tags start with an uppercase letter, objects and members with a lowercase
  one. Remaining characters are ASCII letters or digits. The precise name
  restrictions and directive boundaries are in [HeaderText](lean/AbiLean/HeaderText.lean).
* The client begins with the exact include line shown above, including LF,
  and ends in LF. Its body has the displayed token pattern with a name
  followed by any finite number of dot selections. Local lookup precedes
  global lookup. The old expression must select an integer.

[HeaderRaw.Domain](lean/AbiLean/HeaderRaw.lean) uses grammatical and
evaluation judgments. A supported replacement may remove the requested
field. A malformed header, an unsupported construct or an invalid old read
gives no verdict. [Negative controls](lean/HeaderControls.lean) check this
distinction, including the result of swapping the two headers.

## What the kernel checks

| Claim | Proof and scope |
| --- | --- |
| Bytes to values | [HeaderLex](lean/AbiLean/HeaderLex.lean), [HeaderClient](lean/AbiLean/HeaderClient.lean), [HeaderParse](lean/AbiLean/HeaderParse.lean) and [HeaderElab](lean/AbiLean/HeaderElab.lean) relate executable steps to judgments, including initializer structure and binding. `HeaderRaw.file_iff` and `project_iff` give both directions. |
| Transfer | [HeaderContract.translation and tables](lean/AbiLean/HeaderContract.lean) transfer observations to elaborated environments and result tables. `certified` applies the general boundary theorem. |
| First cause | [HeaderCheck.complete and unique](lean/AbiLean/HeaderCheck.lean) give exactly one site for a loss. Index 0 denotes an absent root. Field positions start at 1 and distinguish a non-record receiver from an absent field. The final position distinguishes a non-integer from a changed integer. Only the first four causes prevent translation. |
| Sufficiency and necessity | The generated certificate exhibits each of the five labels on real source bytes. `HeaderTables.necessary` requires all five when preserving this reporting vocabulary. It does not constrain coarser verdicts. |
| Complete finite tests | [HeaderPaths](lean/AbiLean/HeaderPaths.lean) characterizes successful paths. [HeaderPrint](lean/AbiLean/HeaderPrint.lean) renders legal paths back to bytes. [HeaderSuite.representative](lean/AbiLean/HeaderSuite.lean) preserves the entire report, including the site. `complete` proves the equivalence for both contracts and `loss_iff` supplies a failing member. Duplicates are allowed. An empty suite means there were no legal old reads. |
| Limit across baselines | [HeaderUnseen.impossible](lean/AbiLean/HeaderUnseen.lean) constructs a fresh name missed by any finite fixed list of client files. All its samples agree while a different client loses translation or changes value. |

### What the exit status hides

For a normally exiting Linux process, only the low eight bits are observed.
Within this nonnegative 31-bit range, **8,388,608** integers share each
status. [HeaderScalar.attained_iff](lean/AbiLean/HeaderScalar.lean) realizes
all of them with concrete decimal headers, one fixed client and old value
zero. Recovering the exact value takes 23 additional binary answers in the
worst case, even with adaptive questions. Testing equality to one known
baseline takes just one suitable bit. [HeaderExit](lean/AbiLean/HeaderExit.lean)
models questions about the value. It does not grant a process observer
access to that bit.

The native controls return 0 and 256, then 255 and 2147483647. Each pair
has equal status. A separate printing program shows the full integers.
The return register of the original executable is not measured.

## Reproduce

Use Lean 4.15.0 and Python 3.11+ from the repository root. The first command
uses fixed expectations and needs no C compiler. A fresh native capture
requires Linux x86-64 with GCC, G++, Clang and Clang++ on PATH.

```sh
bash formal/experiments/header_kernel.sh
out=$(mktemp -d)
bash formal/experiments/header_replay.sh "$out/run"
bash formal/experiments/header_replay.sh "$out/recheck" --replay "$out/run"
cmp "$out/run/HeaderTables.lean" "$out/recheck/HeaderTables.lean"
```

The [26 pairs](experiments/header_native.py) include the eight earlier
`coverage_cfg` examples. GCC 14 and Clang 19 in C17 and C++17 produced
12 refusals, eight changed results and six equal results **per build**.
The harness also compared 208 preprocessed token streams with the expected
single-include expansion. The [four sibling probes](experiments/header_pair.py)
add 32 old or new runs. [Exit controls](experiments/header_exit.py) run
separately. Replay validates the captured files against fixed inputs and
outcomes and regenerates Lean source without running archived programs.

## What still requires trust?

The proof starts with supplied bytes and a small language definition.
Files on disk, header search, predefined macros, compiler behavior,
diagnostic interpretation, execution and capture remain external.
For example, compiler limits on nesting and representable record sizes
can reject a grammatical input. The model imposes no such resource bounds.
The evidence assumes 32-bit `int`, normal execution and the stated build
environment. No standard-wide C17 or C++17 front-end theorem follows.

[Record replacement](RECORD_REPLACEMENT.md) adds a size guard for all
declared types and relates sequential LP64 layout to stored bytes and
decoded library loads for the caller-owned record case. The
[plan](../docs/contribute/plans/formal-methods-and-generator-completeness.md#proof-expansion-for-linux-x86-64)
retains the separate compiler and loader obligations.
