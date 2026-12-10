### Changed

- ADR-096 surface delta compares header extensions entry by entry: an
  extension present on one side only opens into one difference per entity
  it records. Below an extension a present empty fact ("observed: none")
  and an absent one ("not collected") still differ; elsewhere an empty
  table equals an absent one. Name matching no
  longer splits a qualified name such as `mylib::task_group` at its first
  colon, so findings about namespaced entities match their differences.
- ADR-096 surface coverage reads the entity of name-keyed extension maps
  (`typedef_origins`, `record_call_traits`, `binary_purity`) and records a
  type or enum that the public-surface closure knows but reaches on
  neither side, by its qualified identity, as out of scope
  (`outside_public_surface`), and an extension fact collected on one side
  only as `evidence_collection_changed`. On the catalog
  the unexplained residual drops from 113 to 34.
