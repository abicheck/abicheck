### Fixed

- **CastXML deduction guides and constraints.** ABIcheck preserves evaluated `explicit` and written constraints on native deduction guides. It reports a tightening when an observed unconstrained template gains a restriction, even if the Clang AST join is unavailable. Comparisons of guide constraints with different encodings now report partial assurance and identify the affected guides.
