### Performance

- Comparing very large C++ header sets such as Intel SVS is much faster on a
  16 GB machine: a side needs less memory, so both are read at the same time when both fit in memory.
- A clang AST of more than 256 MB is compacted by several processes and read a
  run of declarations at a time.
- Several comparison steps no longer search a whole snapshot, or parse the same
  mangled name again, for every finding.
