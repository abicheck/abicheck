# Cached extraction challenge

Run `python -m abiforge.run.cache_equivalence OUT` on Linux x86-64 with
G++ and CastXML. The command requires a new directory. It changes the
included declaration at the same path. Both the library and top-level header
stay unchanged. A separate empty cache receives two concurrent dumps and
a subsequent read. Each measurement runs in a separate process.

The reference lane uses ABICHECK_REFERENCE_MODE. Compare its projected
identity, fields, exported function names and layout profile with the
ordinary cold, warm, incrementally updated and concurrent snapshots.
Compare both pairs using the CLI and require the same findings and ABI
gate, including the moved value field. Full snapshots, logs and reports
remain available in OUT. The check establishes agreement for these inputs.
It does not measure hit rates or prove cache invalidation for other profiles.
