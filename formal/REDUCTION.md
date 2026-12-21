# Reduce an ABI disagreement

Run `python -m abiforge.run.reduce_failure --budget 64 OUT axes.json COMMAND ARGS...`.
Provide a trusted observer explicitly. A trial adds the fresh working directory
as the last argument. The observer reads axes.json there, compiles and runs
the reduced case, and writes failure.json in that directory. Use null for
agreement or an inapplicable edit. A crashing observer stops the run.

Example input and observer output

```json
{"declarations":["R","S"],"flags":["-O2"]}
```

```json
{"phase":"report","rule":"type_field_offset_changed","owner":"R","expected":["R.value:32->64"],"observed":[]}
```

Only exactly matching failures permit a deletion. The budget counts candidate
trials. A fresh initial and final replay are mandatory. The receipt in
reduction.json records whether single-deletion minimality was established.
To reproduce, copy witness/axes.json into an empty directory, run the same
observer with that directory, and compare its failure.json to the receipt's
cause. No observer is selected or executed from the JSON itself.
