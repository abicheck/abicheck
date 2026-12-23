### Fixed

- **An accepted break states that it contributed nothing.** Under
  `acknowledgments.breaks: accept` a run exited `0` while the accepted finding
  kept `gate_contribution: 4`, `run_outcome.gate` said `abi_breaking`, and
  JUnit marked it failed. Every per-finding contribution (JSON, SARIF, JUnit,
  release) is now `0`, `run_outcome.gate` names the gate the exit took, and
  the JUnit case passes. `aggregate` reads `run_outcome.gate`, so it no longer
  blocks on such a report.
- **A release honours `breaks: accept` under the default gate scheme.** A
  directory or package comparison still exited `4` for a break it had
  recorded as accepted unless a severity preset was active. The release JSON
  gains the optional per-library `compatibility_exit_contribution`
  (`release_schema_version` 3.6).
