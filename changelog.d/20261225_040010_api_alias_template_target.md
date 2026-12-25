### Fixed

- A retargeted alias template is an API break, not an ABI break: a signature or a record member that uses it is compared with the target substituted. Such an alias is also no longer taken for an opaque handle (`handle_type_changed`).
