### Fixed

- An edit of a partial specialization with a parameter pack, such as
  `Sequence<0, I...>`, is a `class_template_specialization_changed` finding. It
  was a field finding on a name in the compiler's own spelling.
