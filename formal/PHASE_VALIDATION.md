# Find where a typed observation was lost

Run `python -m formal.experiments.phase_validation old.json new.json facts.json`
with two abicheck dumps of a public C interface. Supply the full independently
measured inventory of moved fields (bits) and changed pointer depths
(zero-based parameter positions) in facts.json. For example,

```json
[
  {"symbol":"R","slot":"b","old":32,"new":64},
  {"symbol":"f","slot":1,"old":0,"new":1}
]
```

The command prints counts after checking extraction, snapshot round trip,
raw detection, gating under default policy and public JSON. It exits with
a diagnostic on the first disagreement. Missing, ambiguous and duplicate
observations cannot establish agreement. Use unambiguous public declarations
and at least one changed observation. Other rule kinds are outside this audit.

For more finding kinds, SARIF and the command line, run
`python -m abiforge.run.phase_campaign OUT`. It compiles its own pairs and
measures the expected facts. See [claim verification](CLAIM_VERIFICATION.md).
