### Performance

- Closure-marker renumbering of a snapshot's surface graph finds and rewrites
  marker-bearing strings in the graph's JSON text instead of walking the
  decoded document in Python. A cold oneDAL dump drops from about 443 s to
  424 s, with identical bundle facts.
