### Fixed

- A snapshot that names an unreadable section but no longer holds that section's stored state is refused by every writer. When the snapshot also had a fact such as the concept-scan result, it was written with the section present and empty.
