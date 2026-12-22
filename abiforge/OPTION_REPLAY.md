# Build options on stripped Linux libraries

Run the same command as the two Linux L2 checklist jobs. Use x86-64
Linux with GCC, Clang, CastXML, binutils and libstdc++ supporting both
string ABIs. The loader check uses glibc diagnostics in the C locale.

```bash
for backend in castxml clang; do
  python -m abiforge.run.upgrade_inventory "/tmp/$backend-inventory.json" --backend "$backend"
done
```

The workflow uploads `inventory.json` with its other checklist artifacts.
Without `--backend` the command still collects the previous measurements
and the spelling inventory, and marks the strict L2 campaign unmeasured.

## Choose an option to investigate

For each of `g++` and `clang++`, inspect `drivers[driver].mechanisms`.
Every exact spelling from the existing help collector has one row. The
row preserves the original help groups. Its `basis` tells you how the
primary review topic was chosen.

- `candidate` means a recognized option name can affect a particular
  mechanism. For instance, `-D` can change a declaration through many
  different macros. Inspect `pending_candidates` for options without a
  value measurement.
- `family` uses a broad spelling family or compiler help group. Investigate
  target support and specific arguments before drawing ABI conclusions.
- `unknown` records an explicit classification gap.

`value_measured` uses the existing inventory's union of fresh probes and
matching historical observations. One measured argument does not establish
coverage of other values or combinations. Unknown options can have
measurements. A failed compilation earns no measurement. Help text is
never executed. These counts stay separate from client and checker results.

## Inspect the old clients

The `l2` section crosses two options within each family under GCC and
Clang. Each provider is built with `-O2 -g0 -s`. Only the stripped shared
library and unchanged public header reach the checker. The driver and
language standard stay fixed within each campaign. A missing frontend,
an excluded header, debug or build enrichment, a wrong object size or a
loader error other than the expected missing import fails the run.

| Family | Provider changes | Independent observation |
|---|---|---|
| `enum-packing` | C17 default, pack 1 or pack 4 × default or short enums | ELF object size and a frozen client reading the old count offset through a bounds-checked byte accessor |
| `dual-visibility` | C++17 libstdc++ dual ABI × default or hidden visibility | Two separate executables import the string-taking function and a second entry point. Both missing imports must be attributed when both switches change |
| `private-string` | Same C++17 grid behind a stable C entry point | Compile-time string size changes from 32 to 8 bytes. The old binary must keep binding and returning 17 |

The first build of each family supplies the clients. The other builds
give eleven replacements per producer. Four C changes and three public
C++ changes break clients. The four clean controls include a packing cap
that preserves layout and all three private string replacements. The
summary checks the row domain, imports, flags, outcomes and targeted
findings again before reporting `option_interactions`. Extra findings
remain in each checker record for inspection. The counts refer only to
these replacements, independently for each frontend.
