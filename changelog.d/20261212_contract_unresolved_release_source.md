### Added

- Package and release JSON reports now carry `contract_unresolved` (top level and per library): the effective `contract.unresolved` value and where it came from — built-in default, an explicit `--config`/`build-config`, or a `--pack` manifest — so a run that accepts incomplete contract coverage shows which file allowed it. Release schema 3.5.
