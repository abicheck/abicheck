# Knowledge-pack witness receipt

`receipt.json` comes from

```bash
python -m abiforge.run.knowledge_witness abiforge/receipts/knowledge
```

run on Linux x86-64 with gcc 13.3.0 and clang 18.1.3 (Ubuntu 24.04).

Each observation builds one small probe twice, once with the default
configuration and once with the option under test. It records either a
`sizeof` read by running the program or the exported symbols read by `nm`,
plus whether the option changed it (`changed`). ADR-098's exporter
(`abiforge/run/knowledge_export.py`) accepts a rule's witness only when the
named probe shows `changed: true` on that toolchain.

`-malign-double` has no effect on x86-64 and is recorded with
`changed: false`. It therefore stays in
`abicheck/compare/layout_build_config.py`'s explicit unwitnessed residue until
an i386 toolchain witnesses it.

To widen a rule's witnessed version span, re-run the campaign under other
compiler versions and add each run's toolchains to this receipt (ADR-098 D8).
