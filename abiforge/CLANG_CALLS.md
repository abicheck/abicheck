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

## Wide vectors on Linux AMD64

This separate campaign needs Clang 19, GNU binutils and the native linker.
It does not execute AVX instructions. On a host without AVX-512 it can
still inspect the assembly of the caller and the provider.

```sh
python -m abiforge.run.clang_vector_spills /tmp/vectors.json --full
python -m abiforge.run.clang_vector_spills /tmp/vectors-short.json
```

Each provider exports eight functions. A 32- or 64-byte vector follows
zero, seven, eight or nine doubles. The first two signatures can place
the vector in register 0 or 7. Eight doubles leave no vector register.
The ninth adds a stack argument before the vector, whose aligned start
moves to offset 32 or 64. The runner checks independently compiled
outgoing stores and incoming loads for every chunk of a spilled vector.

| Clang 19.1.7, stripped ELF and headers | Directed pairs | Breaking | Clean | Changed export occurrences |
| --- | ---: | ---: | ---: | ---: |
| Twelve option histories per side | 144 | 96 | 48 | 256 |
| Three representatives per side | 9 | 6 | 3 | 16 |

Explicit flags and the compilation database both identify the same
changed symbols and transports for all 96 breaks. With the options
omitted the eight declarations stay identical and all 96 go undetected.
The full run compares every result to its representative, including
the default scan and controls. CI runs the short schedule on PRs and
checks both schedules in the scheduled or manually dispatched test.

The Lean theorem `vector_projection` preserves the modeled slot for each
signature. The pair of last-register exports distinguishes 16, 32 and
64 bytes of register capacity. Thus `vector_minimum` requires nine
directed pairs when both endpoint locations are observable. The mapping
from actual Clang options to capacity is empirical. A new target,
compiler version or signature set needs a fresh full replay.

## Packing, SysV and ms_abi on Linux AMD64

The packed-call test builds eleven C exports with Clang 19 at `-O2 -g0`
and strips the library. Each of six packing settings (1, 2, 4, 8, 16 and
default) is crossed with `-mno-avx`, `-mavx` and `-mavx512f`. Both Clang
and CastXML read the headers with the provider compiler and exact options.
Run both schedules locally with

```sh
GITHUB_EVENT_NAME=schedule python -m pytest -q tests/test_clang_call_matrix.py -k packed_vector_calls
```

The runner checks LLVM signatures and optimized assembly before scanning.
It checks the exact old and new call findings for each export in both
directions. It never executes an ISA-specific call.

* A sole 32-byte vector at offset zero can still travel in YMM0 when the
  wrapper alignment drops to one byte. An overlay with a float array can
  also use a vector register. An overlay with an integer scalar stays in memory.
* Seven doubles leave one SSE slot. Packing `struct Prefix { int tag;
  double weight; }` below eight bytes misaligns the double. The prefix
  now travels in memory and leaves YMM7 for a raw or wrapped vector.
* With `ms_abi`, a raw 64-byte vector uses four, two or one indirect
  argument parts and the corresponding XMM, YMM or ZMM result registers.
  The record controls keep a single argument pointer and a hidden result.

| Per frontend | Profiles | Directed pairs | Pairs with changed calls | Pairs with no call change | Changed export occurrences |
| --- | ---: | ---: | ---: | ---: | ---: |
| Full | 18 | 324 | 252 | 72 | 1,296 |
| Representatives | 6 | 36 | 28 | 8 | 144 |

`packed_coverage` and `packed_minimum` prove sufficiency and minimality
for directed pairs of modeled endpoint signatures. The prefix's memory
classification and the indirect part count distinguish all six profiles.
The full replay checks the compiler mapping and all call findings within
each pair of classes. A clean call comparison can still have a layout
break. Every pair with different packing settings must retain the
alignment finding for `Wrap` in the full run. Use the full schedule for
layout coverage and when changing the compiler or declarations.
