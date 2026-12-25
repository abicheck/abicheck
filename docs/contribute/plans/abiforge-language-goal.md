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
| Weights | `research/standard-space/release-edits/classes.csv`: how many of 198 surveyed libraries made the edit in a release step, plus one |
| Generated edits | `abiforge/model/api_basis/` and the older operators |
| Lean model and rows | `formal/lean/AbiLean/ApiBasis/`, exported to `formal/fixtures/api_basis.csv` |
| Measured cells | `abiforge/receipts/api_goal/` |
| Declarations beside the rows | `abiforge/model/api_witnesses.py`, judged by `AbiLean/ApiBasis/Witnesses.lean` and exported to `formal/fixtures/api_witnesses.csv` |

The classes come from the rules of the languages and of the Itanium C++ ABI, not from the operators. The survey is a second, independent source: each of the 493 kinds of edit it saw in released headers must map to a class or to a written reason (`tests/test_api_goal.py`). 135 of its libraries were chosen after the model was written, to test it; they led to 32 of the classes. `constructs.csv` beside it does the same for every production of the C++ grammar and the newer C23 and C++ features.

A row counts only when its client names a declaration that the edit changes: `abiforge/goal.py` reads those names from the changed text. A client of something else keeps and is accepted whatever the edit does.

One row shows one instance of a rule, and a model can compute it for the wrong reason. The witnesses are about 90 other declaration pairs of the same rules: which base lends its tail padding, which vtables a derived class copies, which overload a call picks. gcc and clang must show what Lean computes for each (`python -m abiforge.run.api_witnesses`).

`tests/test_api_goal.py` is a ratchet. It lists the classes still open per track, and a class that leaves the list cannot return. The weekly `api-goal` job of `formal-lean.yml` measures the whole matrix again.

## Status

Reached on 2026-12-25 for the classes of the model: 405 classes, 100 % on each track, 960 measured cells.

| Family | Classes |
|---|---:|
| layout | 138 |
| names, attributes and header files | 52 |
| constants, macros and bodies | 51 |
| C types | 44 |
| special members and operators | 42 |
| templates and concepts | 38 |
| functions and methods | 37 |
| coroutines | 3 |

The model grew from 373 to 405 classes when 135 libraries it was not written from were read ([held-out survey](https://github.com/abicheck/abicheck/blob/main/research/standard-space/release-edits/held-out/README.md)). The heaviest new classes are an include added (107 of 198 libraries), a header file added (85), an include removed (70) and a header file removed (39).

The reviews of each family went past the representative edits and found siblings that are still graded wrongly. They are listed in [known gaps](../known-gaps.md), each with a canary test.

## Variants of each class

One edit per class proves a rule on one example, and the reviews found the defects in its siblings. `abiforge/model/api_variants/` therefore schedules, for each class, instances over the factors that can change the outcome: the operand type (about 40 kinds), its position, the scope of the declaration, the spelling and the standard (C11 to C23, C++11 to C++26). A class gets every value of every factor, and every pair of values when at least 32 of the 198 surveyed libraries made the edit. A combination is left out only by a rule in `rules.py` that names the clause or ABI rule behind it. `formal/lean/AbiLean/ApiVariants/` computes the outcomes from the type.

Reached on 2026-12-25, weighted by the survey, out of 22,437 scheduled instances:

| Track | Share | Instances |
|---|---:|---:|
| Generator | 90.4 % | 18,692 |
| Lean | 90.4 % | 18,692 |
| Checker, with gcc and clang as the oracle | 7.7 % | 1,471 pass, 4 open, of 1,475 measured |

The checker share is low because the measurement was stopped early, not because instances fail: 1,475 instances of 266 classes were measured, most of them a random sample taken before the last merge and the last fixes. The other 17,217 written instances have no measurement. The larger survey changed the weights and the schedule after that measurement, and none of the 32 new classes has a measured variant. The sample stands for those only as an estimate.

* The four open instances have a stated reason in `CAUSES` of `abiforge/variant_goal.py`. One is a checker defect in two instances: a member that turns from an enumeration into the integer type of its representation is graded differently by the two backends. In the other two the Lean model and gcc disagree.
* 97 classes still have scheduled instances with no generator. `python -m abiforge.run.api_variants report` lists them by weight, with what was not measured. The heaviest groups are base classes, virtual functions, templates, bit-fields and anonymous members with an operand of another type.
* `tests/test_api_variants.py` holds the schedule, the table and the three shares, which may only rise.

Measure the rest, then join the rows into the receipts (about 2.5 hours on four cores; the weekly `api-variants` job runs eight shards):

```bash
python -m abiforge.run.api_variants measure rows.jsonl --jobs 4
python -m abiforge.run.api_variants receipts rows.jsonl
```

## Two edits in one release

A release makes several edits, and one can hide, cancel or be merged with another. The pairs of classes are measured on the same three tracks (`abiforge/pairs.py`):

```bash
python -m abiforge.run.api_pairs report
```

**Which pairs.** `abiforge/model/edit_pairs.py` says which client expressions an edit of each class can change: a member's type changes every call that passes the record by value, a new overload every call of that name. Two classes *interact* when one expression depends on both. An edit that only adds a declaration interacts with the edits that take away what it could stand in for. The relation knows no operator. The survey checks it: every pair of edits a library made on one declaration must interact, unless one of them only adds or changes nothing a client can see.

**The other pairs** need no cell. `AbiLean/ApiBasis/Composition.lean` proves the law for every kind of declaration and every client: when each use depends on at most one of two edits, the outcome is the worse of the two single ones.

**The pairs that interact** are made from one release held as data (`abiforge/model/pairs/`), whose records, enums, typedefs, macros, functions, classes and templates are written with each other. An edit is a change of that data, so any two compose. `AbiLean/ApiBasis/Pairs/` states the same release and computes the outcome of each pair (`formal/fixtures/api_pairs.csv`). A cell stands for a pair of classes only when its two edits meet in the declarations (`meeting.py`).

A pair passes when, with each header backend,

* gcc and clang show the outcomes Lean computed, for a client built against the old release and for its source compiled again;
* the report names each of the two edits (`shows.py` says what it must name, from the edit);
* the verdict is no milder than the clients show, and no milder than that of one edit alone unless the clients show that the other undoes it. Nor is it stricter than both.

The weight of a pair is the number of surveyed libraries whose last release step made both edits (`research/standard-space/release-edits/together.csv`).

Reached so far:

| Track | Pairs of classes (of 36,075 that can interact) | Of these, seen together in a release (of 7,464) | Share by weight |
|---|---:|---:|---:|
| Generator, Lean | 13,601 | 5,934 | 85.7 % |
| Checker | 4,663 | 4,639 | 79.2 % |

The checker's row rests on 4,652 pair cells and 310 single edits, each measured with both header backends; none fails.

This goal is **not** complete. What is open:

* 1,530 pairs seen in a release have no cell, because the release holds no declaration on which both edits meet. The heaviest was seen in 12 libraries; together they are 14.3 % of the weight.
* 1,295 pairs seen in a release have a cell that was not measured. Each was seen in one library; together they are 6.5 % of the weight.
* 28,611 pairs were never seen together. 20,944 have no cell and 7,643 have one that was not measured. Pairs of the 32 classes of the held-out survey are all among those without a cell: `together.csv` counts the first survey only.
* Most rows were measured before the detector fixes merged last. All single edits and a sample of 385 pairs were measured again after them, and passed. The weekly CI step repeats the 2,000 heaviest pairs.

`tests/test_api_pairs.py` holds these shares as a floor.

## What 100 % means, and what it does not

* One representative edit per class is generated and judged, in one record or function of moderate size. Other types, scopes and standards are the variants above. Combinations of edits are enumerated only as [above](#two-edits-in-one-release). The closed fragments of `formal/` do that for small records, enums and signatures.
* The Lean model holds for the declarations it can express: x86-64 System V and the Itanium C++ ABI, with the argument forms clients use. Overload resolution is modelled for exact, qualification, reference, promotion and arithmetic conversions, not for user-defined conversion sequences or partial ordering of arbitrary templates.
* Where the compilers differ the model says nothing. gcc exports the complete-object destructor of a class whose virtual destructor became inline, and clang does not.
* A break by rule that this platform hides (an `int` result read as `long`) passes as *non-observable* only when `HIDDEN` in `abiforge/goal.py` lists the edit with what hides it. The list is empty.
* The evidence is a stripped binary and its headers. A library that withdraws a type definition and also changes the layout it no longer publishes breaks a client that allocated the old one, and neither input shows it. The matrix withdraws a definition without changing it (`union_definition_withdrawn`, `used_record_became_opaque`: old client keeps, rebuilt rejects); for such a type the report also says that the new layout was not compared (`layout_unverifiable`).
* A dropped union alternative breaks the old client only when the library still used it, which the same evidence does not show. `union_field_removed` therefore stays a binary break, and the edits whose library never touched the alternative state that ceiling with its reason.
* The matrix is not an error rate on real releases. On a fixed random sample from 78 pairs of released libraries, 12 of 120 findings were false (10 %), 3 of 60 edited declarations with no finding were missed (5 %), and none of 35 decided declarations drawn from the whole interface was; 25 of those 60 could not be decided ([study](https://github.com/abicheck/abicheck/blob/main/research/standard-space/release-edits/held-out/END-TO-END.md)). The checker was the one before the fixes that came out of the study, and the sample was not repeated after them.
* The held-out survey is not finished: 107 of 136 libraries have their second step, and the first 63 have none.
* An include that names another library's header is reported as a risk and has no class: which names it brought is not this library's text.
* MSVC, PE and Mach-O are outside this goal.
