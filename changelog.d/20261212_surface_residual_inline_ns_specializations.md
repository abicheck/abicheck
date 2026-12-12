### Fixed

- **Surface-residual diagnostics match vanished specializations in inline namespaces.** A class-template specialization the new header stops instantiating is now also named by its entity-id spelling, which omits inline namespaces (`fmt::Box<double>` for `fmt::v12::Box<double>`), so its removal is no longer counted as unexplained in the residual audit or ABIForge coverage receipts. Internal measurement only; reports and exit codes are unchanged.
