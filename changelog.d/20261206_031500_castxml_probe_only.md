### Changed

- When an L2 parse has headers that do not compile, the search for them (isolated probes and in-context confirmations) now runs castxml in a probe-only mode: the same command and output validation, but no cache read or write and none of the clang joins a discarded probe result never used. On oneDAL's 610 headers, where 291 do not parse on a host without SYCL/MPI, those joins took most of each probe's time. The returned parse and every verdict are unchanged.
