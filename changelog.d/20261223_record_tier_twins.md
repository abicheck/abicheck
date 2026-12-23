### Fixed

- **One renamed field is one finding.** With headers and debug info together, a
  field rename (`field_renamed`) or a reserved field put into use
  (`used_reserved_field`) in a namespaced C++ record was reported twice, once as
  `Config` and once as `lab::Config`, and counted twice in the summary. The two
  observations now fold into the header-tier finding. Distinct records that
  share a leaf name keep one finding each.
