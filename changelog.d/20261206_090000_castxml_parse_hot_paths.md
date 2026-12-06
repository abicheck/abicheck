### Performance

- The castxml parser's out-of-line `inline` index blanks a header's string
  literals once per file instead of once per matched declaration.
- A declaration's blanked source window is computed once per parse and shared by the
  calling-convention and explicit-instantiation readers.
- Closure-marker renumbering rejects a string without `(` before testing
  the marker spellings.
