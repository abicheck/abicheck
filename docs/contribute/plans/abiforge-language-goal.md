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

The model grew from 373 to 405 classes when 135 libraries it was not written from were read ([held-out survey](../../../research/standard-space/release-edits/held-out/README.md)). The heaviest new classes are an include added (107 of 198 libraries), a header file added (85), an include removed (70) and a header file removed (39).

The reviews of each family went past the representative edits and found siblings that are still graded wrongly. They are listed in [known gaps](../known-gaps.md), each with a canary test.

## What 100 % means, and what it does not

* One representative edit per class is generated and judged, in one record or function of moderate size. Combinations of edits, and every type a class could apply to, are not enumerated here. The closed fragments of `formal/` do that for small records, enums and signatures.
* The Lean model holds for the declarations it can express: x86-64 System V and the Itanium C++ ABI, with the argument forms clients use. Overload resolution is modelled for exact, qualification, reference, promotion and arithmetic conversions, not for user-defined conversion sequences or partial ordering of arbitrary templates.
* Where the compilers differ the model says nothing. gcc exports the complete-object destructor of a class whose virtual destructor became inline, and clang does not.
* A break by rule that this platform hides (an `int` result read as `long`) passes as *non-observable* only when `HIDDEN` in `abiforge/goal.py` lists the edit with what hides it. The list is empty.
* The evidence is a stripped binary and its headers. A library that withdraws a type definition and also changes the layout it no longer publishes breaks a client that allocated the old one, and neither input shows it. The matrix withdraws a definition without changing it (`union_definition_withdrawn`, `used_record_became_opaque`: old client keeps, rebuilt rejects); for such a type the report also says that the new layout was not compared (`layout_unverifiable`).
* A dropped union alternative breaks the old client only when the library still used it, which the same evidence does not show. `union_field_removed` therefore stays a binary break, and the edits whose library never touched the alternative state that ceiling with its reason.
* The matrix is not an error rate on real releases. On a fixed random sample from 78 pairs of released libraries, 12 of 120 findings were false (10 %), 3 of 60 edited declarations with no finding were missed (5 %), and none of 35 decided declarations drawn from the whole interface was; 25 of those 60 could not be decided ([study](../../../research/standard-space/release-edits/held-out/END-TO-END.md)). The checker was the one before the fixes that came out of the study, and the sample was not repeated after them.
* The held-out survey is not finished: 107 of 136 libraries have their second step, and the first 63 have none.
* An include that names another library's header is reported as a risk and has no class: which names it brought is not this library's text.
* MSVC, PE and Mach-O are outside this goal.
