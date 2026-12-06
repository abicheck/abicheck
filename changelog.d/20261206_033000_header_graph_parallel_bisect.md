### Performance

- The header graph's split-and-retry parse after a clang failure now parses
  the groups of each halving wave concurrently (`ABICHECK_HEADER_GRAPH_BISECT_JOBS`,
  default up to 4), with the same parts and failed headers in the same order.
