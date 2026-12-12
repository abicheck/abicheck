### Added

- **Knowledge pack: RTTI loss named as a probable cause from the binaries
  alone (ADR-098).** When a comparison removes `_ZTI`/`_ZTS` typeinfo exports
  of classes whose vtables are still exported, the compare report now groups
  them under one probable cause, `cxx.rtti-dropped.typeinfo-exports`: the new
  build turned RTTI off, consumers using `typeid`, `dynamic_cast` or `catch`
  on those classes fail to load, and the remedy. No headers or build data
  needed. Report-only: findings, verdict and exit code are unchanged.
