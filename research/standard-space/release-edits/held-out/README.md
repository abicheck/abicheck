# Held-out release survey

The [first survey](../README.md) was read while the edit model was written, so it cannot show that the model holds on other libraries. This one can: its libraries and release steps were fixed, and committed, before any difference was read.

## Selection

136 libraries (64 C, 72 C++) that the first survey does not contain. Rule: a `-dev` package present in Ubuntu 22.04, 24.04 and 26.04 (release pocket), and widely used in its field: media, crypto, network, graphics, desktop, numerics, geometry, serialization, testing. Header-only and template-heavy C++ libraries are included on purpose (range-v3, CGAL, glm, asio, xtensor, xsimd, highway, cereal, Catch2, openvdb, osmium, pybind11). Header globs were checked for matching files only.

| Step | Libraries | Releases |
|---|---|---|
| A | the 136 held-out ones | 22.04 to 24.04 |
| B | the 136 held-out ones | 24.04 to 26.04 |
| C | the 63 of the first survey | 24.04 to 26.04 |
