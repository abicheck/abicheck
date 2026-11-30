# Single-factor coverage on Linux x86-64

This campaign compares separately compiled releases and records two independent
outcomes for each edit. One is measured with a compiler, linker or frozen client.
The other is abicheck's verdict with the findings that contributed to it.

| Inventory | Denominator | Meaning of a populated row |
|---|---|---|
| [Grammar](grammar.csv) | Unique production heads extracted from each draft's informative Annex A | A 1 means the draft lists the production. [Observations](observations.csv) link an executed edit to its primary production. |
| [Options](options.csv) | Spellings listed by the installed driver's help for this target | An observed variant was passed to a real build. Other values of an option can have different effects. Driver aliases can describe the same behavior. |
| [Profiles](profiles.csv) | One producer, dialect, target and checker frontend | Counts distinguish measured changes, completed header comparisons and comparisons recovered with DWARF. |

The existing Forge edit-space model has 170 named edit classes with at least
one mapped operator each on the baseline of this campaign. Its operator/seed
matrix contains 421 distinct operators. That measures generator registration.
The grammar index provides a separate external denominator. Mapping one example
to a production gives a lower bound on direct representation in this campaign.
The same production can have many alternatives, semantic constraints and
relevant contexts. The index covers five draft snapshots. C++26, library clauses,
implementation extensions, other targets and other toolchain versions remain open.

## What runs

* **Parameter edits.** Both sides build a shared library. A typed client takes
  the address of the old function. Compile it against both headers and link its
  old object against both libraries. C++20/23 has 39 edits, including the
  standard scalar spellings listed in the model, pointers, references, arrays,
  function and member pointers, enums, records, templates and four preserving
  controls. Here the compatibility observation is the typed function pointer
  and its import. Other uses of a changed public type alias can differ.
* **Header edits.** Change one declaration and compile the old source client
  against both headers. Examples include overload visibility via a using
  declaration, access, inheritance, constant evaluation, deduction and
  constraints. Build both provider artifacts and compare them with their headers.
  A stable exported anchor allows the source tests to run independently of a
  change to an exported function. An unreferenced declaration can fall outside
  the checker's default public surface. A compiler/checker disagreement therefore
  needs scope and attribution review before it is classified as a checker bug.
* **Options.** Freeze the client and change a single producer argument. Record
  nine scalar/layout observations from the loaded provider, the compiler
  diagnostics and the checker findings. Controls establish equivalence only for
  those observations. The optional GCC sweep attempts a toggle for every
  boolean optimizer spelling with a reported enabled/disabled state at the
  baseline. An accepted flag can be ineffective at the current optimization
  level. Unsupported trials and frontend failures stay visible. In the sweep,
  stripped artifacts with matching headers and binaries with matching DWARF
  come from the same producer builds. A DWARF result retains the original
  header-extraction failure in the receipt.

On C++23 both profiles reported BREAKING on all 35 observed parameter link
failures. Among 18 header edits that rejected the old client, GCC/CastXML
reported API_BREAK or BREAKING for 13 and NO_CHANGE for five. Clang/Clang
reported API_BREAK or BREAKING for eight, risk for two and NO_CHANGE for eight.
Consult the observation rows for individual cases. These totals group by
verdict and do not establish that each finding has the right attribution.

## Reproduce

Run from the repository root, using an installed GCC or Clang, binutils and
the selected header frontend.

```sh
python -m abiforge.run.single_factors gcc23.json --std c++23 --cc g++ --backend castxml --sweep-optimizers
python -m abiforge.run.single_factors clang23.json --std c++23 --cc clang++ --backend clang
```

Repeat for c++11, c++14, c++17 and c++20 without the optimizer sweep.
Use a separate receipt filename for each profile. To regenerate the three
summary tables, pass all ten files to
`python research/standard-space/single-factors/summarize.py`.
Each full JSON receipt also retains exact compiler observations, switch
diagnostics, header failures and finding subjects.

The five grammar inputs are the Annex A renderings for
[N3337](https://timsong-cpp.github.io/cppwp/n3337/gram),
[N4140](https://timsong-cpp.github.io/cppwp/n4140/gram),
[N4659](https://timsong-cpp.github.io/cppwp/n4659/gram),
[N4861](https://timsong-cpp.github.io/cppwp/n4861/gram) and
[N4950](https://timsong-cpp.github.io/cppwp/n4950/gram).
Save them as `<draft>.html` and pass their directory to `import_grammar.py`.
