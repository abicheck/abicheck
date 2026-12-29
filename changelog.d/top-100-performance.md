### Performance

- Comparing two releases whose versioned inline namespace renames every declaration
  finishes: rename reconciliation compared every unmatched graph node with every
  other. On ICU a comparison with headers went from no answer to about 4 minutes.
- Large C++ comparisons no longer read every type or function again for each entry
  point, renamed member, record or alias. A GDAL comparison from debug info finishes
  in about 13 minutes instead of not at all; GEOS takes about a quarter less time.
- DWARF extraction decodes entries faster and demangles names in one batch.
- Macro tables, macro environments and namespace alias tables are built once per
  comparison instead of once per finding.
- Comparing large C++ header sets needs less memory: the clang document is stored
  without its include chains, one tree is released before the next is parsed, and
  the second side waits when both trees would not fit in memory.
- A header directory with files that cannot be parsed is dumped with one clang tree
  instead of several, and named specializations cost one clang run less.
- Renumbering lambda types rebuilds only the graph entities that name one, instead
  of holding several copies of the whole graph.

### Added

- `ABICHECK_PERSISTENT_CACHE=0` keeps nothing between runs, for one-off scans. The
  default is unchanged.

### Fixed

- Temporary files of a killed run are removed by the next one. A clang AST of
  several gigabytes could stay in the temporary directory for good.
- C and C++ headers that include `<complex.h>` parse with CastXML on glibc.
- A dump made while CastXML rejected some headers is no longer reused from the cache
  after the cause, such as a missing system header, is gone.
- CastXML dumps of headers with a private member class finish when classes are
  friends of each other. On protobuf the dump never ended.
