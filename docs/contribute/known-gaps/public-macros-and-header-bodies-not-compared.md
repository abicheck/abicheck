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

**Status (2026-12-25): OPEN, narrowed.** Each case below was compiled and run as a client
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
- **A macro saved with `#pragma push_macro`.** The preprocessed text of gcc and
  clang does not show the pragma, so the value `pop_macro` restores is not known.
  A note names the macro as not compared.
- **A macro of a header the caller does not call public.** With `-H api.h` through
  the Python API, or a private directory, a macro another project header defines is
  compared only when a public macro expands through it. A note names the others.

## A release stated by two numbers

A `*_VERSION` name also belongs to configuration formats and protocols, where a
client passes the number to the library. The change is taken for the number of
the release only when the macros of the same stem state one: `MAJOR`, `MINOR`
and `PATCH`, a string that starts with three numbers, or `MAJOR` and `MINOR` under
the name of the library (`FOO_` or `LIBFOO_` for `libfoo`). Another stem with two
numbers gets `public_macro_value_changed`, which is right for a protocol and a
false positive for a release. The headers do not say which it is.
Owner: `abicheck/compare/release_number_macros.py`.
