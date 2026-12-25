### Fixed

- A constraint that compares with an integer constant is ordered by its bound: `sizeof(T) <= 8` to `sizeof(T) <= 4` is `concept_tightened` (API break), the reverse stays `concept_constraint_changed`. Bounds that accept the same integers (`sizeof(T) < 5` and `sizeof(T) <= 4`, `alignof(T) < 8` and `<= 4`) are an equivalent rewrite, and neighbouring bounds on an operand of unknown type stay undecided (`concept_constraint_changed`).
