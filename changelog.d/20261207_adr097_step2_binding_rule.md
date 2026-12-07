### Changed

- **Header export annotations come from one binding rule.** The castxml and clang header backends no longer each decide a declaration's visibility, export match and public-contract fact: both record an export lookup and apply the shared rule in `abicheck/extract/header_binding.py` (ADR-097 step 2). Output is unchanged; the equivalence harness checks that re-deciding these facts from a neutral parse reproduces the export-bound parse.
