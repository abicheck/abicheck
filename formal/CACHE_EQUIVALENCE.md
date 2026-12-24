# One question, one answer

abicheck may answer from a cache, from stored snapshots, in one process or in
many. `analysis_equivalence` asks one question in all these ways and requires
the same exit code and the same report.

```sh
python -m abiforge.run.analysis_equivalence /tmp/equivalence
python -m abiforge.run.analysis_equivalence /tmp/clang --driver clang++ --debug --seed 7 --steps 40
python -m abiforge.run.analysis_equivalence /tmp/one --route damage
python -m abiforge.run.cache_equivalence /tmp/cached
```

Use a new output directory each time. The commands need Linux, CastXML and
G++ or Clang. Exit 0 means every comparison held. `receipt.json` lists the
routes, the count and each difference with its place in the report.

## The reference

A workspace holds two builds of one library. The new one takes ten states: the
same as the old, a field order changed in an included header, an enum value two
includes deep, an array length, a macro, a language standard, another contract
scope, a header that shadows another on the include path, a lost export and a
removed function. All files keep one timestamp, and most edits keep the
length, so only the content tells two states apart.

The reference answer for a state comes from a new process with an empty cache
and `ABICHECK_REFERENCE_MODE=1`, which switches every reuse off. The run stops
if two states share an answer, because then neither could expose a stale cache.

## What is compared

The whole JSON report and the exit code: findings with their order, identity
and severity, verdict, gate, evidence coverage and warnings. Durations and the
time of writing are left out everywhere. A route that may differ further names
the fields:

| Route | Left out | Why |
|---|---|---|
| Another path to the same files | The library path as given | The report repeats it |
| Another checkout | Also `finding_id` | It hashes the absolute path. `canonical_finding_id` is compared |
| Headers in the other order | The recorded header order and its fingerprint | The order is part of the profile |
| Stored snapshots | Library file record, dump provenance, the lexical source scan | A snapshot does not license reading today's sources |

## Routes

| Route | What it does |
|---|---|
| `sequences` | A → B → C → A and A → B → A → B over one cache, options and include paths changed back and forth, and a walk drawn from the seed |
| `runs` | Cold, warm, three times in one process, several processes at once on one cache |
| `places` | Absolute, unnormalized and linked paths, another checkout, a link that starts to point elsewhere |
| `order` | The headers in the other order |
| `stored` | Dumped snapshots, the same loaded and stored twice more, and a live library against a stored one |
| `directories` | Three libraries compared by one worker and by three |
| `damage` | Every cache entry truncated, emptied, altered in the middle or without its sidecars |
| `interruptions` | Processes killed at eight moments, then an ordinary run |
| `versions` | A cache written by an abicheck with another cache version |

Every run also repeats each reference under another hash seed.

[test_analysis_equivalence.py](../tests/test_analysis_equivalence.py) holds the
negative controls. One runs an abicheck whose cache ignores header text and
requires that the harness reports its stale answer. Others lose, repeat, reorder
and alter findings, exit codes and coverage.

`cache_equivalence` is an older and narrower check. It compares projected
snapshots as well as reports for one transitive edit.

## Ideas taken from Rattle

| Principle and source | Problem here | Before | Now | Limit | How it is tested |
|---|---|---|---|---|---|
| An incremental result must equal a clean one (`tests/unproved/incremental.sh`) | A stale entry gives a wrong answer without an error | One edit | Ten states in sequences and walks | One small library | A cache blind to header text |
| Damaged, swapped and stale state is a case, not an accident (`damaged.sh`, `stale.sh`) | A half-written entry is read as a result | Unit tests | Damage to every entry, killed processes | Damage is uniform per run | The run stops when there was nothing to damage |
| Concurrent builds share state (`racing.sh`) | Two writers of one entry | Two dumps | Several processes and workers | A race can stay unseen | The answer after the race is compared too |

## Limits

- Agreement holds for these inputs and this machine. It proves no invalidation
  rule for others and measures no hit rate.
- `finding_id` differs between two checkouts, because it covers the absolute
  source path. Use `canonical_finding_id` to follow a finding across machines.
- One architecture. Build data, sources and packages have no route here.
