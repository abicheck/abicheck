### Performance

- `dump` with C++ headers no longer runs the same clang command twice when a type
  in them needs clang to spell it. On Intel SVS that was 18 s.
- The layouts that depend on a macro are measured while the header graph is built,
  not after it. The answers are the same.
