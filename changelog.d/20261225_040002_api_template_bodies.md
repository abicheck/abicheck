### Added

- `template_body_changed` is reported from the headers alone: the body of a function template, or of a member of a class template, is compared by a fingerprint that ignores the names of parameters and locals. It used to need a source replay.
