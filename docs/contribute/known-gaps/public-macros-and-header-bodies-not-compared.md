---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# What the comparison of public macros and header bodies does not see

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-25): OPEN.** Each case below was compiled and run as a client
of both headers; the canaries repeat that measurement.

## Macros

- **A spelling a client makes a string or pastes.** `#define CAP 16` to
  `(4 * 4)` has one value and one type, so it is no change. A client that writes
  `STR(CAP)` or `CAP##u` sees the tokens. Reporting every respelling would make
  each refactored constant a finding, and the header does not show who
  stringizes it.
- **A branch the parse did not take.** The preprocessor gives one set of active
  definitions. `CAP` under `#ifdef LIB_LARGE` is compared only when the headers
  are parsed with `-DLIB_LARGE`.
- **A macro of an included header.** The inventory covers one public header. A
  macro another project header defines is recorded, and compared when a public
  macro expands through it. When it changes alone, the comparison adds a note
  under "public macro values" and no finding.

## A release stated by two numbers

A `*_VERSION` name also belongs to configuration formats and protocols, where a
client passes the number to the library. The change is taken for the number of
the release only when the macros of the same stem state one: `MAJOR`, `MINOR`
and `PATCH`, or a string that starts with three numbers. A library that states
`MAJOR` and `MINOR` only gets `public_macro_value_changed`, a false positive.
Owner: `abicheck/compare/release_number_macros.py`.

## Header bodies

A body is reported when a private helper, constructor, destructor, constant or
variable it is compiled with changed. A constructor or destructor of a class
template is recorded under the name of the template, and a use names the
specialization, so the two do not meet. Owner:
`abicheck/buildsource/header_bodies.py`.
