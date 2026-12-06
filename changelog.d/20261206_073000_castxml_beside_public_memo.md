### Performance

- The castxml parser's check of whether a system-prefixed header sits beside
  a declared public header is answered once per header instead of once per
  declaration, and the public directories it compares against are worked
  out once per parse. On oneDAL this check took ~80 s of each dump.
