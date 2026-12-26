### Fixed

- **Removing an exported private member function stays a break when a consumer can
  name it.** A friend that the library does not define, a friend template or
  specialization, an explicit specialization of a member template, a
  using-declaration in a friend, a default template argument, and code in an
  internal namespace or in a header that is not public can all call one. The
  snapshot now records which private members only the library can name; without
  that record the removal is a break.
- **A header's code is found behind a macro, a digraph or a string that looks like
  a comment.** With the CastXML backend such a body could be missed, so the
  exports it reaches were not recorded.
