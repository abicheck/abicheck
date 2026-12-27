# Common compiler and linker options on stripped Linux libraries

This campaign asks how a checker reads the options that native projects use
most: instruction set, a feature macro, OpenMP, code generation and linking.
It runs on Linux x86-64 with the Intel DPC++/C++ compiler (`icpx`). The
public header is the same file in every build. Only the command line changes.
Every build uses `-std=c++17 -O2 -g0 -fPIC -shared -s`. The runner rejects
debug sections in the library and in the snapshot.

The full product has 12 x 2 x 5 x 9 x 9 = **9720** builds. **Twelve** are
necessary and enough, under the premises below.

## Reproduce

Run from the repository root in the development environment.

```sh
python -m abiforge.run.build_options /tmp/options.json --cc icpx
python -m abiforge.run.build_options /tmp/options-full.json --cc icpx --full --jobs 4
cd formal/lean
lake build
lake env lean --run BuildOptionsExport.lean | diff -u ../fixtures/build_options.csv -
lake env lean --run BuildOptionsExport.lean -- --layouts | diff -u ../fixtures/build_option_layouts.csv -
```

The host needs a processor with AVX-512, because the client loads and calls
each library. The JSON receipt holds the tokens, the measured layout, the
needed libraries, a SHA-256 digest and the typed findings of each row.

A compiler, linker or client result that differs from
[the model](model/build_options.py) stops the run. A checker answer that
differs is listed for its row, and the run ends with a nonzero status.

## Values

Tokens are given in command line order. Each row takes one value per column.

| Family | Values |
|---|---|
| `isa`, no gate | `none`; `ax512` `-axCORE-AVX512`; `xsse42` `-xSSE4.2`; `x512_then_base` `-xCORE-AVX512 -march=x86-64` |
| `isa`, AVX2 gate | `march_avx2` `-march=haswell`; `x_avx2` `-xCORE-AVX2`; `x512_no_f` `-xCORE-AVX512 -mno-avx512f`; `march512_then_x2` `-march=skylake-avx512 -xCORE-AVX2` |
| `isa`, AVX-512 gate | `march_512` `-march=skylake-avx512`; `x_512` `-xCORE-AVX512`; `mavx512f` `-mavx512f`; `march2_then_x512` `-march=haswell -xCORE-AVX512` |
| `feature` | `off`; `on` `-DWIDE_ID` |
| `openmp`, off | `none`; `q_cancelled` `-qopenmp -qno-openmp` |
| `openmp`, on | `q` `-qopenmp`; `f` `-fopenmp`; `q_then_fno` `-qopenmp -fno-openmp` |
| `codegen` | `none`; `tune` `-mtune=haswell`; `frame` `-fno-omit-frame-pointer`; `fp_precise` `-fp-model=precise`; `zmm` `-qopt-zmm-usage=high`; `vector_width` `-mprefer-vector-width=256`; `no_interpose` `-fno-semantic-interposition`; `no_plt` `-fno-plt`; `unroll` `-funroll-loops` |
| `link` | `none`; `static_stdcxx` `-static-libstdc++`; `static_gcc` `-static-libgcc`; `static_intel` `-static-intel`; `exclude_libs` `-Wl,--exclude-libs,ALL`; `symbolic_functions` `-Wl,-Bsymbolic-functions`; `symbolic` `-Wl,-Bsymbolic`; `gc_sections` `-Wl,--gc-sections`; `now` `-Wl,-z,now` |

Three facts about this driver are easy to get wrong:

* `-march` and `-x` set the same thing, and the last one wins. `-mno-avx512f`
  then adjusts it. `-ax` adds a second code path and defines no macro.
* `-qopenmp` and `-fopenmp` are separate switches. `-fno-openmp` does not
  cancel `-qopenmp`.
* `-qopenmp -qno-openmp` turns OpenMP off for the compiler. The driver still
  links `libiomp5`, so the library still needs it at run time.

The header puts a different alignment, field or both into `struct Packet`
for each of the 3 x 2 x 2 states it can see. All twelve layouts differ.

## Why twelve

A build carries one value of each family and has one layout. So:

* **Necessary.** There are 12 `isa` values and 12 layouts. A set of 11 builds
  misses at least one of each. Either count alone gives the bound.
* **Enough.** The twelve scheduled builds hold every value of all five
  families and every layout. The smaller families ride along at no cost.

The bound is the **maximum** over the families and the layouts. It is not
their sum (49: the families have 37 values, and there are 12 layouts) and not
the product of the families (9720). The released build, with every
family at its first value, is one more build and is not counted.
[Lean](../formal/lean/AbiLean/BuildOptions.lean) proves both parts, and the
Python test compares every row with the exported tables.

"Enough" needs two premises. `--full` tests both on the installed tools:

1. The header sees only the instruction set, the macro and OpenMP. The 120
   combinations of those three are compiled and must give the 12 layouts.
2. A checker's option findings for a build are the findings of its five
   values taken one at a time. All 9720 commands are replayed against the
   released library without headers. A row with any other set of findings is
   counted as an interaction.

What the claim does not cover:

* A checker fault that needs two particular values together, if it depends on
  the headers or on the new library. The replay sees the command only.
* Other compilers, targets, options, spellings and token orders.
* Other records. This one is built so that every header state shows up.
* Faults in the generated code itself. The client reads the layout and calls
  nothing that would run vector or OpenMP code.

## What a checker must say

Each row is compared both ways, with the build's `compile_commands.json` and
without it. The database has one entry, whose command compiles and links.

* A changed layout is `BREAKING`, with `Packet`'s size and alignment in the
  measured numbers. A break that quotes the wrong processor's size fails.
* An unchanged layout is never a break. This holds without build data too.
* Without build data the header alone cannot show the change. Such a miss is
  counted in the summary and is not a failure. The report warns that `Packet`'s
  layout depends on macros that nothing states, and gives its size with and
  without each.
* Each changed option leaves its own `build-option:` or `link-option:`
  finding, and there is no other such finding. `EXPECTED` in the model states
  the kind for every value.

| Value | Finding | Reason |
|---|---|---|
| `isa` that changes the processor | risk | vector types may pass in other registers, and old machines may not run the code |
| `ax512`, `openmp`, `codegen` | compatible note | names a cause; a break it leads to shows in the layout |
| `symbolic`, `symbolic_functions` | risk | a program can no longer replace the library's own calls |
| other `link` values | compatible note | the contract with the program stays |
| `x512_then_base` | risk | `-march=x86-64` is in effect, and a command does not show whether that is the compiler's default |
| `feature` | none | a project's own macro is judged by the declarations it changes |
| `q_cancelled` | none | the last token puts the released state back |

A finding must also describe what is in effect. For `march2_then_x512` a
note about `haswell` is wrong, and so is a note about
`-mprefer-vector-width` with any width but 256.

`-qopenmp` needs `libiomp5` at link time. If the installation does not ship
it, the runner links an empty library with that name and says so in the
receipt (`openmp_stand_in`). The fixture calls nothing from it.

## Measured results

Measured on 2026-12-26 with icpx 2026.2.0 and `--full`.

| Measurement | Result |
|---|---|
| Scheduled builds, distinct layouts | 12, 12 |
| Header combinations compiled, distinct layouts | 120, 12 |
| Breaks found with build data (forward, reversed) | 11 of 11, 11 of 11 |
| Breaks missed without build data (forward, reversed) | 11 of 11, 11 of 11 |
| False breaks | 0 |
| Rows with a checker disagreement | 0 of 12 |
| Replayed commands with a disagreement | 0 of 9720 |
| Replayed commands where families interact | 0 of 9720 |

The misses without build data are recorded in
[known gaps](../docs/contribute/known-gaps.md).

## Thirteen builds for the other switches

The product above has the options that change a layout in twelve ways. Native
projects also use many plain switches: `-msse4.2`, `-maes`, `-mavx512vl`,
`-fprofile-arcs`, `-ftest-coverage`, `-fno-plt`, `-Os` and so on. A
[second campaign](model/switch_options.py) asks one thing of each: does the
checker see it?

```sh
python -m abiforge.run.switch_options /tmp/switches.json --cc g++
python -m abiforge.run.switch_options /tmp/switches.json --cc icpx
```

The header has one field for each of 36 macros that these switches set. The
compiler's own preprocessor says which fields a build has, so the model cannot
agree with itself. For each build the checker must find exactly those fields, the
right size of the record before and after, and one finding per switch with the
right values on both sides, in both directions.

Eight switches have no finding of their own. Four are seen as a field:
`-DNDEBUG`, `-pthread` and both `-D_FORTIFY_SOURCE` values. Four state a default:
`-frtti`, `-fexceptions`, `-fsized-deallocation` and `-fno-short-enums`. For those
the campaign only checks that nothing false is reported.

Many switches fit into one build. Two need separate builds only when one hides
the other: `-O1` and `-Os` fill the same slot, and every macro of `-mavx` is also
one of `-mavx2`. Thirteen switches hide each other pairwise, from `-msse3` up to
`-march=icelake-server`. So **thirteen** builds are necessary, and the schedule
shows that they are enough. The bound holds for these 36 fields. A header that
also tests `__nehalem__` could show `-march=nehalem` beside `-mavx`, and eleven
builds would do. [Lean](../formal/lean/AbiLean/SwitchOptions.lean)
proves both.

Seeing each switch is not seeing each **pair**: a fault that needs two switches
together can escape the thirteen builds (`pairs_are_not_covered`).

### Ninety-three builds for every pair

```sh
python -m abiforge.run.switch_options /tmp/pairs.json --cc g++ --pairs
```

These builds show every two switches side by side in one command, unless one
hides the other. The largest group of switches that must stay apart has 93
members, so **93** builds are necessary, and the schedule shows that they are
enough. [Lean](../formal/lean/AbiLean/SwitchPairs.lean) proves both. A fault that
needs three switches together can still escape.

Sanitizers add up: `-fsanitize=address -fsanitize=undefined` has both, and the
checker names them as one setting. Address, thread and memory exclude each
other, and so do leak and the last two.

The pairs found one false finding. `-std=c++11 -fsized-deallocation` compared
with a C++17 build was reported as a change of the switch, although both have
sized deallocation. This is fixed.

| Measured on 2026-12-27 | Switches | 13 builds: disagreements | 93 builds: disagreements |
|---|---|---|---|
| g++ 13.3 | 102 | 0 | 0 |
| clang++ 18.1 | 111 | 0 | 0 |
| icpx 2026.2.0 | 116 | 0 | 0 |

`-O2`, `-std=c++17` and `-march=native` are left out: the first two are the
released build, and the third names another processor on every machine. Windows
switches are not part of any campaign.

## Other processors and SYCL

A [third campaign](model/target_options.py) asks the same of the options of
AArch64, 32-bit ARM, MIPS, RISC-V and POWER, and of three SYCL and offload
options of icpx. It compiles and links without the target's C library, and runs
nothing.

```sh
python -m abiforge.run.target_options /tmp/targets.json
```

| Target | Compiler | Builds | Disagreements |
|---|---|---|---|
| AArch64 | `aarch64-linux-gnu-g++` 13.3, headers read by clang and by CastXML | 14 | 0 |
| AArch64 | clang++ 18.1 | 14 | 0 |
| ARM, MIPS r5 and r6, RISC-V, POWER | clang++ 18.1 | 12 | 0 |
| SYCL and offload | icpx 2026.2.0 | 3 | 0 |

A GNU cross compiler has its target in its name and in no option. The clang
header parse now takes the target from the compiler, also when only the build
data names it and it is installed. Before, it read the header
for x86-64.

Clang and GCC do not define the same macros for one command: `-mcpu=neoverse-n1`
sets `__ARM_FEATURE_AES` in clang only, and `-mstrict-align` keeps
`__ARM_FEATURE_UNALIGNED` in GCC only. A layout behind such a macro is read
wrongly by the clang parser for a GCC build. CastXML asks GCC and reads it
right. `Target.clang_adds` lists both cases.

`-fsycl-link` and `-fopenmp-targets=spir64` make no shared library here (one
writes a relocatable object, the other needs a device runtime that the package
does not ship). For these two the option is only in the recorded command.

This campaign tests one option at a time and has no Lean proof.
