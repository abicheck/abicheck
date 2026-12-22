# Checking Linux release calls against compiled clients

This campaign tests functions whose ELF names survive a change in where
values travel. The input is a stripped library and its public header.
The compiler is Clang 19 targeting Linux i386, x86-64 or AArch64. Each
library links with LLD 19, `-nostdlib -shared -s -Wl,-z,defs`. No foreign
loader, target SDK or debug information is used.

## Reproduce

Run on Linux x86-64 with Clang 19, LLD 19 and GNU binutils.

```sh
python -m abiforge.run.clang_call_matrix /tmp/calls.json --full
python -m abiforge.run.clang_call_matrix /tmp/calls-short.json
python -m abiforge.run.clang_call_verify /tmp/calls-short.json --reference /tmp/calls.json
cd formal/lean
lake build
lake env lean --run ClangCallsExport.lean | diff -u ../fixtures/clang_calls.csv -
```

The runner builds old and new libraries with different private revisions.
It also compiles a separate client translation unit for each profile.
It checks the caller instructions against the provider definitions in
LLVM IR and verifies the exported names and ELF target. It never runs
a call with a known ABI mismatch. These are compiler observations, not a
measurement of runtime crashes.

For i386, the runner checks the callee's actual stack adjustment in assembly.
A function taking one word cannot use more than one argument register.
When all words fit in registers, changing who would clean the stack has
no effect. For a variadic control Clang can annotate a fixed parameter
with `inreg` while the i386 backend reads it from the stack. The runner
requires that stack read. Explicitly fixed conventions and C++ reference
parameters are further controls.

## Measured with Clang 19.1.7

| Directed upgrades | Comparisons | Breaking | Clean | Changed exports across rows | Reduced comparisons |
| --- | ---: | ---: | ---: | ---: | ---: |
| i386 C register arguments and stack cleanup | 256 | 224 | 32 | 720 | 64 |
| x86-64 C++ deleted copy | 16 | 8 | 8 | 40 | 4 |
| AArch64 C++ deleted copy | 16 | 8 | 8 | 40 | 4 |
| AArch64 C++ destructor and `trivial_abi` | 4 | 2 | 2 | 8 | 4 |
| Total | 292 | 242 | 50 | 808 | 76 |

Each row compares the old caller with the replacement definition. The
verifier requires the exact changed symbols and before/after transports,
rejects extra findings and checks both directions. The counts include
repeated profiles and describe only these fixtures.

- With the actual options, the checker identifies all 242 breaking rows.
- With just the target and common options it identifies the two header edits
  and misses 240 flag-dependent rows.
- With `--build-info compile_commands.json --depth headers`, the dump
  pipeline reads the actual compile command
  from a database per library. The verifier requires the same results as
  with explicit flags. The database supplies header options only. No L3
  build facts enter the verdict.

## Why the reduction is safe here

The [Lean model](../formal/lean/AbiLean/ClangCalls.lean) gives three, five,
seven and eight effective i386 profiles for one through four argument words.
The four-word signature distinguishes all eight, including both cleanup
rules. The full fixture therefore requires 64 directed keys. For each
deleted-copy target, the ABI modes 4.0 and 3.8 share a representative,
as do 5 and latest. Each target needs four directed keys. Both settings
of the destructor fixture are kept in both directions.

The proof assumes that measurements agree within each key and distinguish
different keys. The full replay checks these premises with both endpoint
call images and checker results. An independent short run rebuilds 28 of
52 libraries and replays 76 of 292 comparisons. Diagonal upgrades have
different endpoint evidence even when the checker is silent. Counting
verdict strings alone would give a different minimum. The proof does
not cover arbitrary flag combinations, alternative frontends or programs.
