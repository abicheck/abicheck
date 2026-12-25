---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Goal: every edit of a C or C++ header generated, proved and checked

## The goal

Every edit class of the C and C++ API model is covered on three tracks:

| Track | A class is covered when |
|---|---|
| **Generator** | an abiforge operator makes the edit in a library that builds |
| **Lean** | the formal model computes both outcomes of that edit from its declarations |
| **Checker** | abicheck judges it correctly from a stripped binary and headers, with the CastXML and the Clang header backend, and gcc and clang show the outcomes Lean computed |

The target is 100 % on each track, reached in the order in which libraries make the edits.

The two outcomes are those of a program written against the old release. `old_client`: does the built program keep running with the new library? `rebuilt`: does its source still compile against the new header, and with the same result? The checker's verdict bounds follow from them. No expectation is taken from the checker.

## How it is measured

`abiforge/goal.py` joins the parts, and one command prints the matrix and every gap:

```bash
python -m abiforge.run.api_goal report
```

| Part | Where |
|---|---|
| Classes (the denominator) | `abiforge/model/edit_model.py`, `edit_model_api.py` |
| Weights | `research/standard-space/release-edits/classes.csv`: how many of 62 surveyed libraries made the edit in one release step, plus one |
| Generated edits | `abiforge/model/api_basis/` and the older operators |
| Lean model and rows | `formal/lean/AbiLean/ApiBasis/`, exported to `formal/fixtures/api_basis.csv` |
| Measured cells | `abiforge/receipts/api_goal/` |
| Declarations beside the rows | `abiforge/model/api_witnesses.py`, judged by `AbiLean/ApiBasis/Witnesses.lean` and exported to `formal/fixtures/api_witnesses.csv` |

The classes come from the rules of the languages and of the Itanium C++ ABI, not from the operators. The survey is a second, independent source: each of the 336 kinds of edit it saw in released headers must map to a class (`tests/test_api_goal.py`).

A row counts only when its client names a declaration that the edit changes: `abiforge/goal.py` reads those names from the changed text. A client of something else keeps and is accepted whatever the edit does.

One row shows one instance of a rule, and a model can compute it for the wrong reason. The witnesses are about 80 other declaration pairs of the same rules: which base lends its tail padding, which vtables a derived class copies, which overload a call picks. gcc and clang must show what Lean computes for each (`python -m abiforge.run.api_witnesses`).

`tests/test_api_goal.py` is a ratchet. It lists the classes still open per track, and a class that leaves the list cannot return. The weekly `api-goal` job of `formal-lean.yml` measures the whole matrix again.

## Status

Reached on 2026-12-25 for the classes of the model: 373 classes, 100 % on each track, 894 measured cells.

| Family | Classes |
|---|---:|
| layout | 135 |
| constants, macros and bodies | 46 |
| C types | 43 |
| names | 43 |
| special members and operators | 38 |
| functions and methods | 35 |
| templates | 33 |

The reviews of each family went past the representative edits and found siblings that are still graded wrongly. They are listed in [known gaps](../known-gaps.md), each with a canary test.

## Variants of each class

One edit per class proves a rule on one example, and the reviews found the defects in its siblings. `abiforge/model/api_variants/` therefore schedules, for each class, instances over the factors that can change the outcome: the operand type (about 40 kinds), its position, the scope of the declaration, the spelling and the standard (C11 to C23, C++11 to C++26). A class gets every value of every factor, and every pair of values when at least 14 surveyed libraries made the edit. A combination is left out only by a rule in `rules.py` that names the clause or ABI rule behind it. `formal/lean/AbiLean/ApiVariants/` computes the outcomes from the type.

Reached on 2026-12-25, weighted by the survey, out of 18,411 scheduled instances:

| Track | Share | Instances |
|---|---:|---:|
| Generator | 88.4 % | 14,666 |
| Lean | 88.4 % | 14,666 |
| Checker, with gcc and clang as the oracle | 9.4 % | 1,521 pass, 4 open, of 1,525 measured |

The checker share is low because the measurement was stopped early, not because instances fail: 1,525 instances of 270 classes were measured, most of them a random sample taken before the last merge and the last fixes. The other 13,141 written instances have no measurement. The sample stands for those only as an estimate.

* The four open instances have a stated reason in `CAUSES` of `abiforge/variant_goal.py`. One is a checker defect in two instances: a member that turns from an enumeration into the integer type of its representation is graded differently by the two backends. In the other two the Lean model and gcc disagree.
* 97 classes still have scheduled instances with no generator. `python -m abiforge.run.api_variants report` lists them by weight, with what was not measured. The heaviest groups are base classes, virtual functions, templates, bit-fields and anonymous members with an operand of another type.
* `tests/test_api_variants.py` holds the schedule, the table and the three shares, which may only rise.

Measure the rest, then join the rows into the receipts (about 2.5 hours on four cores; the weekly `api-variants` job runs eight shards):

```bash
python -m abiforge.run.api_variants measure rows.jsonl --jobs 4
python -m abiforge.run.api_variants receipts rows.jsonl
```

## What 100 % means, and what it does not

* One representative edit per class is generated and judged, in one record or function of moderate size. Other types, scopes and standards are the variants above. Combinations of edits are not enumerated here. The closed fragments of `formal/` do that for small records, enums and signatures.
* The Lean model holds for the declarations it can express: x86-64 System V and the Itanium C++ ABI, with the argument forms clients use. Overload resolution is modelled for exact, qualification, reference, promotion and arithmetic conversions, not for user-defined conversion sequences or partial ordering of arbitrary templates.
* Where the compilers differ the model says nothing. gcc exports the complete-object destructor of a class whose virtual destructor became inline, and clang does not.
* A break by rule that this platform hides (an `int` result read as `long`) passes as *non-observable* only when `HIDDEN` in `abiforge/goal.py` lists the edit with what hides it. The list is empty.
* The evidence is a stripped binary and its headers. A library that withdraws a type definition and also changes the layout it no longer publishes breaks a client that allocated the old one, and neither input shows it. The matrix withdraws a definition without changing it (`union_definition_withdrawn`, `used_record_became_opaque`: old client keeps, rebuilt rejects); for such a type the report also says that the new layout was not compared (`layout_unverifiable`).
* A dropped union alternative breaks the old client only when the library still used it, which the same evidence does not show. `union_field_removed` therefore stays a binary break, and the edits whose library never touched the alternative state that ceiling with its reason.
* MSVC, PE and Mach-O are outside this goal.
