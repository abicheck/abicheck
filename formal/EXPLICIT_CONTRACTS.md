# Explicit contract experiment

Run `python formal/experiments/explicit_contracts.py old.json new.json` on two
declarations of the same symbol. Each file has this shape.

```json
{"schema":1,"symbol":"process","clauses":{"input_range":[0,10],"result_range":[0,8],"min_bytes":1,"nonnull":false,"alignment":4,"returns_nonnull":true,"ownership":"borrow"}}
```

Old inputs must remain admissible and new results must meet old promises.
Ranges are closed integer intervals. Buffer requirements specify minimum
length in bytes, non-nullness and power-of-two alignment. Ownership must
stay unchanged (borrow or consume). Each clause is independent. For example,
raising the input lower bound to 1 produces a counterexample of 0.

Exit 0 means the stated clauses are preserved. Exit 1 reports at least
one counterexample. Exit 2 means unknown (empty, unsupported, invalid or
one-sided clauses without a known violation). Supply well-formed envelopes.
This experiment neither extracts contracts nor verifies implementations.
It does not affect the ABI verdict or release policy.
