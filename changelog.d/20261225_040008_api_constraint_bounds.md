### Fixed

- A constraint that compares with an integer constant is ordered by its bound: `sizeof(T) <= 8` to `sizeof(T) <= 4` is `concept_tightened` (API break), the reverse stays `concept_constraint_changed`. Both read as a rewritten constraint.
