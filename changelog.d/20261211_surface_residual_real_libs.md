### Changed

- **ADR-096 surface-residual measurement on real libraries.** The structural snapshot diff compares records that share one identity key as a multiset, and coverage now credits a version-sentinel typedef's successor, compiler-generated members spelled with header-side template arguments, and unexported members of private records. Measured residual on zstd, libpng, fmt, oneTBB, oneDAL and spdlog releases drops from 141 to 2 (one of them a missing access-widening kind). Internal measurement only; reports and exit codes are unchanged.
