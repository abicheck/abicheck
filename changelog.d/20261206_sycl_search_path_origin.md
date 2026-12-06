### Fixed

- **Stop reporting `sycl_plugin_search_path_changed` for a runtime installed in another directory.** Plugin search paths are now compared relative to each side's own library directory, so an old and a new SYCL runtime tree installed under different roots no longer produce a search-path risk finding. A changed `sycl/` subdirectory or a changed directory outside the tree is still reported.
