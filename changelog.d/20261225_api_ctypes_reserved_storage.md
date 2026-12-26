### Fixed

- `used_reserved_field` is decided from the bytes a new member takes, not from
  how the types are spelled. `void *reserved[4]` becoming a function pointer
  and `reserved[3]`, or one reserved word split into several members or
  bit-fields, is now compatible. It was reported as members moved, retyped and
  removed. A member that runs past the reserved bytes is still a break.
- The debug-information tier no longer repeats a verified reserved-field use or
  field rename as a removed, moved or retyped member.
- `layout_build_config_unverified` no longer calls a member that reuses old
  bytes "absorbed by padding".
