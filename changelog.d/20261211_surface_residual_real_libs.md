### Changed

- **ADR-096 surface-residual measurement on real libraries.** The structural snapshot diff compares records that share one identity key as a multiset, and coverage now credits a version-sentinel typedef's successor, compiler-generated members spelled with header-side template arguments, and unexported members of private records. Measured residual on zstd, libpng, fmt, oneTBB and oneDAL releases drops from 139 to 1. Internal measurement only; reports and exit codes are unchanged.
