### Performance

- The unparseable-header search runs each castxml probe for its outcome
  only: no XML parse and no calling-convention preprocessor replay. It
  asks `castxml --help` once per castxml binary instead of once per parse.
  It also shares resolved quoted-include paths across a request, its
  worker threads included. A cold oneDAL `dump` drops from ~284 s to
  ~264 s with identical bundle facts.
