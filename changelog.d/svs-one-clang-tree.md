### Performance

- Numbering the closures of a snapshot takes less than half the time, and a graph
  that names closures is no longer registered anew entity by entity (Intel SVS).
- For libraries with more than 10,000 exports, `compare` looks for exports the
  headers hide in a process of its own, beside the build evidence step.
  `ABICHECK_SIDE_PROCESSES=0` keeps it in this process.
- `dump` with the CastXML frontend reads clang's tree once for all of its joins. It
  used to repeat the compiler probes for each join and to read the tree back from
  disk (Intel SVS: 48 s).
- Header walks no longer visit every node of a skipped subtree only to learn which
  file it ends in, and the type a slot names is resolved once per type.
