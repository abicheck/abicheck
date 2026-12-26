### Fixed

- An edit of a partial specialization with a parameter pack, such as
  `Sequence<0, I...>`, is a `class_template_specialization_changed` finding. It
  was a field finding on a name in the compiler's own spelling.
- A binary-only dump records the same facts with and without a C++ demangler
  installed. Without one it left out what debug info says about the members of
  the exported classes, so a comparison could miss a removed inline function.
