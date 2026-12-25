# Held-out release survey

The [first survey](../README.md) was read while the edit model was written, so it cannot show that the model holds on other libraries. This one can: its libraries and release steps were fixed, and committed, before any difference was read.

## Selection

136 libraries (64 C, 72 C++) that the first survey does not contain. Rule: a `-dev` package present in Ubuntu 22.04, 24.04 and 26.04 (release pocket), and widely used in its field: media, crypto, network, graphics, desktop, numerics, geometry, serialization, testing. Header-only and template-heavy C++ libraries are included on purpose (range-v3, CGAL, glm, asio, xtensor, xsimd, highway, cereal, Catch2, openvdb, osmium, pybind11). Header globs were checked for matching files only.

| Step | Libraries | Releases |
|---|---|---|
| A | the 136 held-out ones | 22.04 to 24.04 |
| B | the 136 held-out ones | 24.04 to 26.04 |
| C | the 63 of the first survey | 24.04 to 26.04 |

## What was scanned

The scans were stopped before the plan was finished. Every number below counts only finished scans.

| Step | Planned | Scanned | Not scanned |
|---|---:|---:|---|
| A | 136 | 135 | 1 library |
| B | 136 | 107 | 29 libraries |
| C | 63 | 0 | all |

The first survey's step was scanned again with the extended scanner (63 libraries), because it now also records includes, header files, static assertions, constraints and literal operators.

## Result

| | Step A | Step B |
|---|---:|---:|
| Headers compared | 3126 | 2116 |
| Headers changed (comments aside) | 1111 | 825 |
| Changed, with no label | 156 | 90 |
| Observed labels | 375 | 333 |
| Labels with a class | 363 | 330 |
| Labels with a written reason instead | 12 | 3 |
| Occurrences | 29492 | 21979 |
| Edit classes seen | 233 | 228 |

The model did not hold unchanged. It had no class for what 57 of the 135 libraries of step A did (a public header includes another file) and for what 48 did (a header file is new). Those, and the other constructs in [`../constructs.csv`](../constructs.csv), became 32 classes; the model has 405.

A changed header with no label was read for a sample of 21. Most differ in preprocessor conditions (89 of the 246 differ in nothing else), in bodies of inline functions, or in spelling. One hides an edit the scanner cannot see: libva adds a bit-field to an unnamed structure inside a union.

`edits-a.csv`, `patterns-a.csv` and `classes-a.csv` hold step A, the `-b` files step B. The files one directory up join both steps with the first survey.
