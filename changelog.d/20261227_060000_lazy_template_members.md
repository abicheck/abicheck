### Fixed

- With the Clang backend, a class nested in a class template that the header only names in signatures gets the members its template declares. A member that padding absorbs there no longer reads as an ABI break.
- With CastXML, a base class in an inline namespace that loses its implicit assignment (a member became `const`) is no longer reported as another base class.
