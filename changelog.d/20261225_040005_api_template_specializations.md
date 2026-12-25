### Added

- `class_template_specialization_changed` (risk): a partial or explicit specialization of a class template was added, removed or got other constants, so the same arguments select another definition after a rebuild. It is an API break when the selected definition lacks a public member the old one had. The Clang header backend no longer repeats the change as a removed type.
