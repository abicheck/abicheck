# Generated libraries and confusable names

Two campaigns look for wrong reports where no one wrote an example. Both hold
abicheck to the measurements described in
[CLAIM_VERIFICATION.md](CLAIM_VERIFICATION.md), never to an expected report.

```sh
python -m abiforge.run.identity_campaign /tmp/identity
python -m abiforge.run.generated_edits /tmp/edits --seed 7 --cases 100 --seconds 900
python -m abiforge.run.generated_edits --replay /tmp/edits/discrepancy-0.json
```

Use a new output directory each time. The commands need Linux, binutils,
CastXML and GCC or Clang.

## Names that are easy to confuse

`identity_campaign` states 16 small libraries in which two entities look alike:
the same leaf name in two namespaces, typedef chains, alias templates, private
and public records with one tag, overloads, ELF aliases, symbol versions and
others. Each has one edit of one entity and rewrites that must change nothing.

| Rewrite | What it does |
|---|---|
| `reorder` | Declares the same things in another valid order |
| `respell` | Calls a type by another of its names |
| `rename` | Renames something no consumer can see |
| `relink` | Passes the object files to the linker in the other order |

For every scenario the campaign first measures that the edit moves only its
owner and that each rewrite moves nothing. It then requires that a rewrite alone
is `NO_CHANGE`, that the edit gives the same findings with the rewrite on either
side, that no finding names a sibling and that a second comparison, which warm
caches answer, repeats the first. Findings are compared with their values, and
so is the verdict.

A name that stands for several records in the debug information cannot be
settled without a header. The report then says so in `coverage_warnings`.

## Generated edits

A case goes through these steps:

1. A seed proposes C or C++ declarations. It may propose invalid ones.
2. Every selected compiler checks them. Each declaration a compiler refuses is
   dropped until all accept the rest, within a compile budget.
3. The seed proposes an edit, and the compilers accept or refuse its result.
4. Both sides are built, measured and compared by abicheck. A client built on
   the old side is loaded with the new one and compiled against its header.

The generator never predicts what an edit does to the ABI.

| Scenario | What it checks |
|---|---|
| `single`, `multiple` | One edit, or three in a row |
| `ordered_pair`, `reversed_pair` | Two edits. Each case has a pair of its own and tests one order: as proposed, or turned around when that compiles |
| `cancellation` | An edit and its undoing are no change |
| `inverse` | The new side is given as the old one |
| `twin` | A neutral edit beside a real one changes no finding |
| `control` | A neutral edit alone is no change |
| `unknown` | abicheck sees a stripped binary only and may not call it compatible without saying what it could not see |

| Status | Meaning |
|---|---|
| `agree` | The report and the measurements agree. The only pass |
| `discrepancy` | They do not. One case per rule and expected value is saved and replayable, and the first `--reductions` of these are reduced |
| `rejected` | No valid library or edit within the budget |
| `unsupported` | An observer has no answer: a fact cannot be measured, or the client does not work with its own library |
| `failed` | A tool crashed |

The run exits 1 on any `discrepancy` or `failed`, and when nothing agreed.
`--cases`, `--seconds`, `--declarations`, `--proposals`, `--compiles`,
`--compile-seconds`, `--reductions`, `--reduction-trials` and `--jobs` bound it.
`receipt.json` lists the budget, compiler versions, statuses, operations and the
finding kinds seen. The same seed and compilers give the same cases.

The programs contain structs, unions, classes, templates, enums, typedefs, bit
fields, arrays, nested records, packing, function pointers, variadic functions,
aggregate parameters and returns, bases, virtual functions, two translation
units, hidden symbols, symbol versions and compiler flags. Only ISO syntax is
used, because CastXML 0.8.0 crashes on some GNU extensions, such as a pointer to
an undeclared C enum. abicheck reports that crash as an error.

## From a failure to a regression test

A `discrepancy-N.json` holds the seed, the edits, both sides' source, the
compiler and its flags, the measured changes, the rule and entity, the smallest
case found and whether single-deletion minimality was reached or the budget ran
out. Reduction uses [reduce_failure](REDUCTION.md): a smaller case counts only
when it fails by the same rule on the same entity.

```sh
python -m abiforge.run.promote_failure /tmp/edits/discrepancy-0.json \
    --bug-class identity.record_removal_hidden_by_homonym --name short_name
```

An artifact holds a program. Replaying or promoting it compiles and runs that
program with your rights, so use only artifacts of runs you trust.

The command replays the case first and refuses one that no longer fails. It
writes `tests/regressions/generated/short_name.json` with the case and what was
measured. It never stores what abicheck said, so it cannot turn a wrong report
into the expected one. The committed case fails in
`tests/test_generated_regressions.py` until the defect is fixed. Name an
existing bug class, or add one to `tests/regressions/`.

A pull request runs the identity campaign and up to 24 generated cases from
seed 0. A case that would start after 420 seconds is skipped.
The [scheduled workflow](../.github/workflows/compatibility-assurance.yml) takes
a new seed each day and up to 400 cases.

## Ideas taken from Rattle

| Principle and source | Problem here | Before | Now | Limit | How it is tested |
|---|---|---|---|---|---|
| Propose freely, let the compiler drop what is wrong (`tests/random`) | Hand-written examples repeat what their author thought of | Edit operators on fixed seeds | Seeded libraries and edits | Nine declarations by default | A planted invalid declaration is the only one dropped |
| Expected values come from another source than the tool (`tests/random`) | A generator that predicts the answer shares its mistakes | Operator rules | Measurements, a loader run and a recompile | Rules cover 54 kinds | Falsified reports are found |
| Two names, one entity, and one name, two entities (`compiler/driver/tests/collisions`) | A finding lands on the wrong record | One scenario of four namespaces | 16 scenarios and 4 rewrites | Linux ELF | A finding moved to a sibling is found |
| Edit sequences, not single edits (`compiler/driver/tests/random_edits`) | Edits hide or undo each other | 20 ordered pairs | Pairs, triples, undoing and inverse | At most 3 edits | Cancellation and twin scenarios |

## Limits

- A passing run shows agreement on its cases. It proves nothing about others.
- The compiler that builds a case also measures it. A second compiler repeats it.
- A generated client takes addresses and sizes. It does not call every function.
- Platforms other than Linux ELF, SYCL, build data and sources are not generated.
