### Fixed

- castxml snapshots now name class-template specializations the way the clang backend does: defaulted template arguments are spelled (`descriptor<double, mylib::minkowski_distance<double>>`, not `descriptor<double>`) and inline namespaces are kept (`crypto::v1::Context`), so a castxml baseline compared with a clang dump no longer reads those records as removed and added. The clang layout pass now also sizes a specialization whose defaulted arguments clang's layout dump elides. Extractor generation 132: older castxml snapshots are re-dumped.
