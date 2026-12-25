### Fixed

- **A changed inline body is reported without sources.** The body of a public
  inline, `constexpr`, `static` or member function is compiled into the client,
  but the header comparison read `v * 2` to `v * 4` as `NO_CHANGE` unless
  sources were replayed. It now reports `inline_body_changed`
  (`COMPATIBLE_WITH_RISK`) with CastXML and Clang. A renamed parameter, local or
  member, a type written through another alias, and an `assert` that only moved
  to another line are no change. When the body also gained a call or a read of
  library data, the finding for that dependency is the only one. A public
  body is also reported when a private helper, constructor, destructor, constant,
  enumerator or variable it is compiled with changed. Public function
  template bodies still need source replay. Create new snapshots on both sides
  to use this.
