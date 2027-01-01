### Performance

- Comparing two C++ libraries with headers does less repeated work. The names of
  templates are scanned from bracket to bracket instead of character by character,
  aliases are looked up by the names they spell, and overload sets are built only
  when a `const` overload is gone.
- The header graphs of a pair are diffed once, and the id of a graph is hashed when
  it is read instead of after every pass that adds to the graph.
