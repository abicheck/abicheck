# Which declaration edits do library releases make?

abiforge needs an order in which to cover edits of a C or C++ header, and a denominator that does not come from its own operators. This survey reads the public headers of 62 released libraries (37 C, 25 C++) in two distribution releases, Ubuntu 22.04 and 24.04, and names every difference between the two sides.

## Method

`survey.py scan` parses each header of a library with libclang and records its declarations. `survey.py diff` compares the two records and labels each difference with a construct and an edit (`method, param_retyped`). It imports neither abicheck nor abiforge, so a mistake in either cannot hide an edit from it. [`packages.txt`](packages.txt) lists the packages, header globs and include directories.

Only headers present and parsed on both sides are compared, at most 60 per library. A library counts once per label however many declarations it changed: one library that renames 5000 enumerators is one library.

| File | Content |
|---|---|
| [`edits.csv`](edits.csv) | 336 observed labels: libraries, occurrences, one example |
| [`patterns.csv`](patterns.csv) | how common each kind of declaration is |
| [`labels.csv`](labels.csv) | the edit classes (`abiforge.model.edit_model`) each label belongs to, or the reason it has none |
| [`classes.csv`](classes.csv) | libraries and occurrences per edit class: the weights of the [API goal](../../../docs/contribute/plans/abiforge-language-goal.md) |
| [`together.csv`](together.csv) | the edit classes of each library's step and how often it made each: which two occur in one release |
| [`same_declaration.csv`](same_declaration.csv) | the pairs of classes some library made on one declaration |

## Result

The most widespread edits are a macro's value changing (43 libraries, mostly version numbers), a function added (40), a macro added (35), a typedef added (26), a record added (25), a forward declaration added (19), and members, enumerators and function-like macros added (17 each). For C++ the first are a member function added (16), a constructor or other overload added (14 and 13), a friend declared (13), and a member function's parameter retyped or the function removed (12 each).

Before this survey 27 constructs of the edit model, member functions, constructors, macros, callbacks and unions among them, had one class, `any`. An operator that touched such a construct once counted as covering it.

## Limits

* Two releases of one distribution. A package whose upstream version did not change between them contributes nothing.
* The scan sees declarations, not layouts, so a member inserted counts for both the class where later members move and the one where padding absorbs it.
* Weights order the work. A class the survey never saw is still in the denominator, with weight one.

## Reproduce

Extract the `-dev` packages of `packages.txt` from both releases into `OLD` and `NEW` (`dpkg -x`), with libclang 18 importable:

```bash
python survey.py scan OLD NEW scan0.json --packages packages.txt --shard 0/4
```

Run the other shards the same way, then:

```bash
python survey.py diff scan?.json --edits edits.csv --patterns patterns.csv --labels labels.csv --classes classes.csv \
    --together together.csv --same same_declaration.csv
```

`together.csv` and `same_declaration.csv` were written on 2026-12-25 from the packages of that day. Security updates since the first scan changed five libraries of 62 slightly, so their counts can differ from `classes.csv` by one or two; one new label (`method, return_top_level_cv`) has no row in `labels.csv` and is left out.
