### Fixed

- **Comparing a directory of libraries that share headers no longer hangs.**
  With the CastXML front end, one library's header graph could wait for a second
  graph while that graph's library waited for the first one's CastXML run.
  Without a `--timeout`, `compare` then never ended.
