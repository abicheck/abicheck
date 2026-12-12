### Added

- **Field and method access widening is now reported** — a class member
  moving up the access lattice (`private` → `protected` → `public`) now
  yields the new COMPATIBLE kinds `field_access_widened` and
  `method_access_widened`. Before, only narrowing was reported and a
  widening left no trace in the report. Exit codes are unchanged
  (ADR-096).
