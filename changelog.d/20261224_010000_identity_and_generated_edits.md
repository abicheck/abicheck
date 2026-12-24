### Fixed

- Members that trade places inside an unnamed struct (`struct { int x; int y; } s;`) are reported, also in arrays and nested records, and so is a nested struct that becomes a union. It was NO_CHANGE with headers and with debug information. Snapshots written before this version do not hold the nested shapes, so re-dump a baseline to compare them.
- A private C record with the same tag as a public one no longer changes the public record's result, and the order in which object files were linked no longer decides which of them is compared. Every changed definition is. Without headers the report now says that such a name has several definitions.
- A declaration that uses `Box<int>` instead of an alias template for it, or another template both versions define, is no longer called a renamed declaration.
- The implicit constructors of a new type are no longer listed as added functions when the old headers declare no type at all, or another type of the same last name.
- A class that gains a polymorphic base is no longer reported to have lost its field `_vptr`. The base and vtable changes are still reported.
- The size of a pointer member is known from Clang's debug information, which leaves it to the address size. Changes of such members and the packing of their record are now judged as with GCC.
- A member that becomes a bit-field in the same place, or stops being one, is no longer reported to have moved.
- A removed record is reported even when a record of the same last name stays, such as `ns::R` beside `R`, or a namespace takes its full name.
