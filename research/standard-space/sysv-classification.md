# Counting candidate changes on the SysV boundary

[The catalogue](sysv-change-classes.csv) groups observations by the requirement
that changes and the operation observing it. Its 76 predicates have 216 links
to 208 evidence identifiers. The latter come from the [186 historical
entries](sysv-boundary-crosswalk.csv) and [22 additional native
entries](sysv-boundary-additions.csv). The legacy column named `class` in
[the evidence join](sysv-boundary-evidence.csv) identifies an entry. An entry
can itself run a matrix of cases, including controls.

A scenario fixes operands and premises such as a symbol, a loader namespace,
a register prefix or a constructor phase. Group scenarios when they ask the
same question of the boundary. Split them when preserving one obligation
still permits a failure of another. For example, a version node can survive
admission while the symbol of that version disappears. Conversely, changing
an ABI tag and changing an inline namespace can both remove the old lookup
key. This is a review convention. It gives neither a minimal partition nor
an upper bound on all possible ABI failures.

The `source` field refers to [rule IDs](sysv-boundary-rules.csv), a specific
implementation or language section, or an application contract. Multiple IDs
give relevant rules for the group. The table records selected links supported
by fixtures. It does not assert that every witness exercises every listed
rule or that all incidental effects have been recorded.

| Scope | Rows | Question asked |
| --- | ---: | --- |
| abi | 47 | Does a binary obligation such as register preservation, address computation or symbol availability change? |
| context | 12 | Does resolution, representation or interpretation depend on a particular environment, runtime or embedded client assumption? |
| protocol | 13 | Does a required interaction change, such as ownership, callback order or initialization retry? |
| behavior | 3 | Does the selected value or effect change with the binary mechanism intact? |
| api | 1 | Does a source construct cease to compile with preserved binary addresses? |

These scopes describe the question. For the verdict, check evidence for
a legal scenario that worked before and fails after replacement. Such a
witness suffices for an existential ABI break. If a premise is missing,
report the observed change, the condition and the missing fact. The
`external_fact` column applies per fixture, including for some binary
predicates. A changed behavior or an application protocol alone cannot
establish an ABI break. The classification adds no checker input and no
diagnostic code.

## What each supplemental fixture contributes

The [native tests](../../tests/test_sysv_boundary_witnesses.py) are linked by
function name in the additions table. Each row below explains the observable
used for classification.

| Supplemental identifier | Predicate | Distinction exercised |
| --- | --- | --- |
| elf-image-target-mismatch | load.image | An LP64 loader encounters an incompatible ELF class before binding. |
| dependency-dso-unavailable | load.dependency | The new dependency must be found in the deployment. |
| elf-required-export-removed | binding.name | A previously available external key disappears. |
| cxx-abi-tag-linkage-name | binding.name | An ABI tag changes the spelling of that key. |
| cxx-inline-namespace-linkage-name | binding.name | A namespace change also changes the key. |
| exported-object-alias-split | storage.alias | A write through one name stops being visible through the other. |
| versioned-tls-alias-first-use | storage.alias | The same identity question is asked after version lookup and TLS initialization within a thread. |
| compiled-enum-value | value.embedded | Interpretation of a previously compiled discriminator can change at fixed width. |
| array-cookie-user-pointer | lifetime.cookie | The need to recover a count for array deletion affects the displacement to the user pointer. |
| elf-exported-object-extent | storage.extent | A smaller exported array no longer covers the old range. |
| scalar-storage-representation | object.scalar | Equal-width integer and floating-point storage decode differently. |
| enclosing-tail-rounding-stride | object.rounding | Alignment changes the next element address even when field offsets agree. |
| cross-dso-rtti-identity | rtti.identity | Type information identity depends on the definitions selected across DSOs. |
| glibcxx-string-capacity | object.stdlib | The caller and provider can disagree on the libstdc++ string ABI and available storage. |
| callee-saved-rbx | return.gpr | A live RBX value is lost across the call. |
| partial-return-regression | return.gpr | A caller tolerating the old RBX loss can still depend on R12. |
| mode-byte-transitions | return.direction and return.x87-mode | CLD and EMMS restore separate obligations even when their instructions are interleaved. |
| stack-restoration | return.rsp | A return with immediate cleanup moves the caller's stack position. |
| direction-flag-on-return | return.direction | The caller expects DF clear. |
| mxcsr-control-state | return.mxcsr | The caller depends on preserved MXCSR controls. |
| x87-control-state | return.x87-control | The x87 control word is independently observable. |
| callee-saved-gpr-combinations | all six return.* predicates | The joint fixture also exercises x87 mode after MMX, independently of control word restoration. |

Two other entries link to two predicates each. The
[immovable argument fixture](../../abiforge/run/sysv_cxx_deleted_moves.py)
contains both by-value parameters and returned objects. The
[member pointer fixture](../../abiforge/run/sysv_cxx_member_pointers.py)
covers base conversion of a data displacement and a method receiver.
Changing which member is selected under a fixed encoding instead belongs
to `member.selection`. Similarly, a destructor effect at a retained slot
differs from loss of an exported thunk. The
[empty member fixtures](../../abiforge/run/sysv_cxx_empty_members.py)
separate changed addresses from invalid C++20 designator order on rebuild.

## Why the counts differ

The joint return fragment has six GPR bits and five other bits. It admits
2,048 masks per side and 4,194,304 ordered pairs. The new losses are
`new & ~old`. With the entry name fixed, there is one empty outcome,
2,047 nonempty loss masks from a clean baseline and 2,046 from a partial
baseline. A partial baseline cannot newly lose every bit. The latter two
sets have different old-value text. The 4,094 outcomes in
`test_sysv_return_all_pairs_match_lean` count projected reports for this
fragment only. They imply no corresponding bound on instruction decoding
or arbitrary diagnostic operands.

Check the links from the repository root with

```sh
python - <<'PY'
import csv
from pathlib import Path
from abiforge.run.sysv_catalog import catalog_counts

def rows(name):
    with (Path("research/standard-space") / name).open() as f:
        return list(csv.DictReader(f))

classes = rows("sysv-change-classes.csv")
entries = rows("sysv-boundary-evidence.csv")
print(catalog_counts(classes, entries))
print(len(classes), sum(len(c["witnesses"].split()) for c in classes), len(entries))
for r in rows("sysv-boundary-rules.csv"):
    assert any(r["rule"] in c["source"].split()
               and r["representative"] in c["witnesses"].split()
               for c in classes), r["rule"]
PY
```

## Remaining obligations

Use the [profile](sysv-profile.json) to decide which toolchain and runtime
premises apply. Historical probes of other configurations, such as wider
vector extensions, do not extend the profile implicitly. A link to a
representative leaves open the derivation of all applicable rules and
interactions, proof of diagnostic preservation under reduction, validation
of extracted facts and side-specific sufficiency and necessity of checker
inputs. [The proof ledger](sysv-obligations.csv) tracks these separately.
Fixture minima cannot automatically be inherited by a predicate.

Even a single callback observation permits arbitrary histories. For any
finite probe suite, a provider can agree on all sampled histories and omit
a callback only after a longer sequence. A finite generator for such a
protocol needs an explicit restriction on state or a proved equivalence
that preserves the relevant observations.
