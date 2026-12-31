### Fixed

- **Virtual-base slot changes in stripped ELF builds.** On Linux x86-64, the checker can report a reorder of public direct virtual bases from their RTTI and primary vtable slots. The comparison checks that the original conversion slot reaches a different subobject in the replacement.
