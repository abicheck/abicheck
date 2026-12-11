### Changed

- ADR-096 surface coverage matches a symbol-keyed difference to a finding
  that names the entity as declared (`audio::kMaxChannels` for
  `_ZN5audioL12kMaxChannelsE`), finds the owner of a name-keyed path entry
  (`elf_rtti_access._ZTI6Circle`), and lets a finding about a type explain a
  parameter or return type spelled with it. A template member's owner keeps
  its template arguments. New scope dispositions: `benign_elf_osabi` (the
  SYSV/GNU OS/ABI byte the platform detector deliberately ignores) and
  `specialization_not_instantiated` (a specialization the new header only
  stopped instantiating). `inline_namespace_moved` covers moved records'
  qualified spellings, and a constructor finding explains its record's call
  traits. The ELF OS/ABI set moved to `model/elf_facts.BENIGN_OSABI`.
