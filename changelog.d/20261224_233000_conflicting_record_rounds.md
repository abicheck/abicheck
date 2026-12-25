### Fixed

- When a library has several C records with one tag and more than one of them changed, every changed one now goes through all checks. A `struct` that became a `union` was missed, and a changed member type could be called ABI-equivalent because another record's member of that name was. The report's per-detector counts include these findings. The order in which object files were linked no longer changes how an alignment change is reported.
