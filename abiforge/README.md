# abiforge

A completeness generator for C/C++ ABI and API checkers.

abiforge enumerates a formally stated space of library edits, builds every
old/new pair with real compilers, and derives each pair's ground truth
independently of any checker:

* from the C/C++ language rules and the platform ABI (SysV/Itanium layout,
  mangling, vtables, ELF symbol binding and versioning), declared per edit
  operator;
* from an execution oracle: consumer programs built against the old library
  are run against the new one, and the new header is compiled by consumers.

A checker under test then answers for each pair through an adapter, and
abiforge reports which part of the space the checker covers and where its
answer departs from the ground truth.

The goal is evidence, not anecdotes: to show, for an explicitly stated space,
that a checker detects every class of change in it, and to say exactly which
part of the language is inside that space and which is not.

The [oneDAL scenario crosswalk](../research/onedal-coverage/scenario-basis.md) traces package observations to reusable edits and identifies obligations that still lack a witness.

The [formal language and consumer scenario plan](../docs/contribute/plans/abiforge-formal-language-scenarios.md) covers C qualifiers, union and bit-field layout, C++ overload resolution, and mixed-version ELF upgrades. It includes reproduction commands and the measured checker coverage.

The [SYCL coverage plan](../docs/contribute/plans/abiforge-sycl-coverage.md) distinguishes synthetic edits, real toolchain builds and device execution. The [coverage ledger](coverage_ledger.json) also records SYCL kinds awaiting an operator.

The [C++ parameter campaign](../research/standard-space/coverage-map.md#one-enclosing-c-parameter-declarator) replays single-layer declarator combinations and checks which spelling variants share a type-transition representative. Its stable-symbol lane verifies header extraction independently of export removal.

## What it is made of

```text
abiforge/
├── model/        # the space: configs and toolchains, seeds, the edit model
│                 #   (edit classes from C/C++ layout rules), expectations
├── operators/    # the edit operators and their declared ground truth
│                 #   (core, elf, cxx, platform, symbols, layout)
├── run/          # build, snapshot via a checker, run consumers, reconcile,
│                 #   tiers (PR / nightly / weekly), pair reports
├── checkers/     # adapters for the checkers under test (abicheck today)
├── COMMON_EDITS.md  # the edits maintainers make most, and what generates each
├── coverage.py   # coverage of the space and of a checker's finding kinds
├── coverage_ledger.json  # the ratchet: declared and verified coverage
└── known.py      # known checker mismatches (strict xfails with their reason)
```

## The completeness claim

"Complete" is only meaningful against a stated space. abiforge makes three
separate claims and keeps them apart:

1. **The space** (`model/space.py`, `model/edit_model.py`): its axes
   (construct, language and standard, config feature, build and consumer
   toolchain, evidence, edit class) and what is explicitly outside it. A
   model class no operator generates is a reported gap, never dropped.
2. **The generator covers the space**: every edit class has an operator
   (`coverage.py` reports the rest), and for the record-layout fragment the
   enumeration is proved complete in Lean (`formal/`, `formal/FRAGMENT.md`).
3. **The checker detects the space**: the run reports, per tier, which
   expected finding kinds the checker produced, and every disagreement is
   either fixed in the checker or recorded in `known.py`. Where an operator
   states exact rows (`model/exact.py`: kind, entity, member, old/new values
   with units, multiplicity, inside a declared scope), a right verdict and
   right kinds are not enough: a wrong member, value, missing, duplicated
   or unexpected in-scope row is a `wrong-detail` mismatch, and a row the
   configuration's evidence cannot establish is unknown (`evidence-limited`),
   never a pass.

What is proved, what is tested and what is assumed follows
`formal/README.md` § Boundaries: the abstract space and operators can be
proved; that C/C++ text realizes an abstract edit, and that a checker is
right, are tested.

## Running it

abiforge is driven from the abicheck test suite today:

```bash
# PR tier (fixed configs, every operator x seed x compiler x header backend)
pytest tests/test_abi_edit_corpus.py -m integration

# nightly / weekly tiers (covering arrays over the config space)
ABICHECK_EDIT_CORPUS_TIER=nightly pytest tests/test_abi_edit_corpus_matrix.py -m edit_corpus_nightly

# coverage report and ledger
python -m abiforge.coverage report RESULTS_DIR
python -m abiforge.coverage ledger  # check for drift, use --write after catalog edits
python -m abiforge.run.report RESULTS_DIR
```

The standard integration lane builds representative compiler profiles and
checks the resulting binaries, client behavior and ABI verdicts. The
`abiforge_full` tests rebuild the complete compiler option domains and verify
the compact schedules against their reference observations. The
[AbiForge matrices workflow](../.github/workflows/abiforge-matrices.yml) runs
these tests weekly and on manual dispatch. On a pull request it runs the
matrices whose own test changed; the label `ci:full` adds those whose AbiForge
dependencies changed.
Mark new complete-matrix tests with both `integration` and `abiforge_full`.
If the campaign is reached only through a subprocess, pass its module name
to `abiforge_full` so the planner can follow its dependencies.

```bash
python scripts/verify.py --profile full --only integration
python scripts/verify.py --profile full --only abiforge-matrices
```

## Checking a report against measurements

`python -m abiforge.run.claim_campaign OUT` compares abicheck's findings with
what binutils and the compiler measured. `phase_campaign` names the first
phase that lost a fact, and `bounded_domains` runs small ABI domains in full.
See [claim verification](../formal/CLAIM_VERIFICATION.md) for outcomes, trust
assumptions and limits.

## Checking other tools

The core (space, operators, expectations, oracle, coverage) does not import
any checker. A checker plugs in through `checkers/<name>.py`, which provides
`snapshot`, `answer`, `kind_names`, `kind_catalog` and
`header_backend_problem` (see `checkers/abicheck.py`). Today the operators'
expectations are spelled in abicheck's `ChangeKind` vocabulary; evaluating a
second checker needs a translation of that vocabulary into its findings,
plus its adapter.

`checkers/abidiff.py` and `checkers/abicc.py` do that for libabigail and
ABICC at the level all tools share: a maintainer decision (break, source-only
break, compatible, unchanged) and explanation details (entity, fields, size,
offsets, affected functions). `python -m abiforge.run.competitors OUT
--select pilot` runs abicheck, abidiff, ABI Dumper→ABICC and ABICC on XML
descriptors on the same built pairs (`dwarf+headers` and
`stripped+headers`); receipts in `receipts/competitors/`.

## Union and bit-field fragments

`operators/fragments.py` generates the union and bit-field edits of the
compatibility-space research on the `c_layout` seed (`model/fragments.py`):
same-size union retypes, member add/remove at fixed layout, `char[N]`
extents around 8 and 16 bytes, bit-field widths 1/7/8/9/15/16/17/31/32,
`unsigned : 0` barriers inserted and removed before and after a field,
packing rebuilds (including alignment-only fixtures) and `-O2` controls.
Each operator's exact rows come per configuration from an independent
layout model (`model/layout_model.py`, SysV x86-64 gcc/clang, default
packing and `-fpack-struct=1`); `tests/test_abiforge_layout_model.py`
checks that model against compiler probes and raw DWARF. Other
configurations are not applicable, with the reason. The model is finite
evidence over this fragment, not a statement about all of C or C++.

```bash
python -m abiforge.run.fragment_campaign OUT   # receipt.json + cells.csv
```

## Clang compiler-option interactions

The [build option campaigns](BUILD_OPTIONS.md) cover instruction sets, OpenMP,
code generation and link options with 12 builds out of 9720, and 116 other
popular Linux switches with 13 builds, or 93 for every pair. A third campaign
reads the options of AArch64, ARM, MIPS, RISC-V, POWER and SYCL.

The [Clang 19 campaign](CLANG_ABI.md) compares stripped Linux providers with
and without exact header flags. It includes 16 pairs, their compiler and
loader witnesses, and a Lean schedule of 69 out of 256 replacement builds.

The [directed Clang upgrades](CLANG_ROUTES.md) add 20 scenarios for
alternative driver arguments, linker behavior, standard library choice,
layout randomization and controls. The schedule covers both upgrade
directions and preserves refusals caused by incompatible scan profiles.

The [remaining Clang candidates](CLANG_FRONTIER.md) include Linux i386
calling conventions, cross-target layout, exception models and the
driver and link limits in the three combined campaigns.

The [Linux call matrix](CLANG_CALLS.md) compiles callers and providers on
i386, x86-64 and AArch64. It compares explicit build flags with options
recovered from each library's compile database and a target-only baseline.

## GCC compiler-option interactions

The vector-mangling campaign fixes C++17, GNU/Linux x86-64 ELF and one public
`probe(Vec)` declaration, then crosses four binary axes. GCC's
`-fabi-version=3/4` selects the primary mangling, `-fabi-compat-version=3/4`
selects the compatibility spelling, `-fvisibility=default/hidden` controls
export of the names, and `-O0/-O2` checks optimization invariance for this
fixture. [GCC C++ dialect options](https://gcc.gnu.org/onlinedocs/gcc-14.2.0/gcc/C_002b_002b-Dialect-Options.html)

| Representative flags (ABI, compatibility, visibility, optimization) | Vector exports | Frozen ABI-3 and ABI-4 clients | Full profiles |
|---|---|---|---:|
| `3, 3, default, O0` | ABI-3 name | binds, missing | 2 |
| `4, 4, default, O0` | ABI-4 name | missing, binds | 2 |
| `4, 3, default, O0` | Both names at the same address | binds, binds | 4 |
| `4, 3, hidden, O0` | Neither name | missing, missing | 8 |

GCC 14.2.0 matched the model in all 16 replacement builds. The two clients
are linked once against their respective ABI-3 and ABI-4 baselines. Each
run checks the replacement's release marker before the vector call, then
checks its return value or the loader's exact missing import. The binary-only
checker must report a break attributed to each lost import. The reference
run also compares checker verdicts and each finding's kind, symbol, impact, and affected symbols
within each export class. When the primary mangling changes and the old
name disappears, the binary-only checker currently reports
`FUNC_PARAMS_CHANGED` on the lost import. The fixture uses the same
declaration in every profile.

Four replacements are necessary because a build can exhibit only one of the
four required export sets. The table supplies one per set, and the complete
run checks every model-to-representative assignment against both frozen
clients and both binary comparisons. From the `3, 3, default, O0` baseline, a
one-switch sweep misses the ABI-4-only case. Changing the primary version
alone retains the ABI-3 compatibility alias.

```sh
python -m abiforge.run.compiler_option_interactions /tmp/options-full.json
python -m abiforge.run.compiler_option_interactions /tmp/options-compact.json --compact
pytest tests/test_compiler_option_interactions.py -q
```

The compact run uses four replacement builds, eight client runs and eight
checker comparisons, down from 16, 32 and 32, respectively. Both runs also
build and execute the two baseline controls. Re-run the full reference after
changing the compiler, fixture, or observation. The integration test compares
independently built full and compact runs using the certified mapping.

### Concrete GCC 14.2 ABI version values

The same public vector function has a reference grid across the documented
primary and compatibility version values. The primary domain is omitted,
`0`, and `2` through `19`. GCC rejects `-fabi-version=1`. Compatibility
includes omitted and `0` through `19`, with `1` producing a warning and
falling back to `2`. The reference also crosses omitted `-Wabi` with
`-Wabi=2` and `-Wabi=4` to exercise both vector manglings.

The 1,260 replacements produced four distinct stripped ELF files by byte
identity. Both frozen clients and binary comparisons ran against each ELF
class. Those checks yielded three distinct joint export and client outcomes
because either primary name can supply the same pair of exports. Keeping
four representatives preserves exact ELF inputs. The full reference records
diagnostics for each option combination. `-Wabi=2` supplies the legacy alias
when the compatibility version is omitted. An explicit
`-fabi-compat-version=0` restores the modern-only export on the default
primary ABI.

```sh
python -m abiforge.run.gcc_abi_version_values /tmp/gcc-abi-values-full.json
python -m abiforge.run.gcc_abi_version_values /tmp/gcc-abi-values-compact.json --compact
```

### RTTI and exception handling

For one explicitly exported polymorphic class, the GCC campaign crosses
RTTI, exception handling, default/hidden visibility and `-O0/-O2`. The
frozen host catches a throw from the provider. A separately linked plugin
imports `typeid(Item)` from that same provider. The ELF oracle reads the
relocation and on-disk value at the vtable's RTTI pointer slot.

| RTTI | Exceptions | Frozen typeinfo import | Vtable RTTI pointer | Frozen host |
|---|---|---|---|---|
| on | on | binds | points to `_ZTI4Item` | catches `Item` |
| on | off | binds | points to `_ZTI4Item` | call returns |
| off | on | binds | null | catches `Item` |
| off | off | missing `_ZTI4Item` | null | call returns |

GCC 14.2.0 reproduced all four outcomes across the 16 reference builds.
Four builds are necessary and sufficient for the joint observation. Each
build exhibits one outcome, and an independently rebuilt representative
reproduces its class's exports, pointer, client result and stripped-checker
findings. The checker reports the simultaneous loss of `_ZTI4Item` and
`_ZTS4Item` as breaking. With exceptions still enabled it reports
`NO_CHANGE` for `-fno-rtti`, while the ELF oracle records a null RTTI pointer.

```sh
python -m abiforge.run.rtti_exception_options /tmp/rtti-full.json
python -m abiforge.run.rtti_exception_options /tmp/rtti-compact.json --compact
```

### Warning enablement and error promotion

The unused-parameter fixture crosses warning enablement, global promotion,
specific promotion or demotion, and the position of the specific switch.
The reference exercises 20 distinct argument lists. The same declaration
with a used parameter compiles to identical bytes in every profile.
For the unused parameter, GCC 14.2.0 produced eight quiet builds, five
warning builds and seven rejections with the expected JSON diagnostic.

A specific `-Werror=unused-parameter` can enable the warning in addition to
promoting it. Reversing that option and `-Wno-unused-parameter` changes
whether the build is rejected. `-Wno-error=unused-parameter` takes precedence
over global `-Werror` while leaving an enabled warning visible. All thirteen
accepted replacements produce byte-identical ELF files, run the frozen
client, and compare as `NO_CHANGE`. Three representatives are the minimum
for the required diagnostic outcomes, each of which needs its own build.

```sh
python -m abiforge.run.warning_option_interactions /tmp/warnings-full.json
python -m abiforge.run.warning_option_interactions /tmp/warnings-compact.json --compact
```

### x86-64 calling convention and build data

The C17 target campaign crosses `-mabi=sysv/ms`, outgoing argument frame
accumulation, and `-O0/-O2`. One frozen assembly caller sets distinct values
in the candidate argument registers and reserves the Microsoft shadow area.
The provider calls a seven-argument function so it also uses outgoing stack
arguments. The resulting values are 1234 for SysV and 4356 for the Microsoft
convention. Both profiles export the same `route` name.

GCC 14.2.0 produced two client and stripped-ELF outcomes across the eight
builds. Abicheck reads the stripped pairs as `NO_CHANGE`. With the recorded
compile commands it reports `-mabi` drift as a risk, and the outgoing frame flag
and the optimization level as compatible changes. All eight joint observations
differ, so they need all eight builds.
The two client and stripped-ELF outcomes need two representatives. Both
minimum schedules were rebuilt independently and compared with the full run.

```sh
python -m abiforge.run.machine_abi_options /tmp/machine-abi-full.json
python -m abiforge.run.machine_abi_options /tmp/machine-abi-joint.json --compact
python -m abiforge.run.machine_abi_options /tmp/machine-abi-runtime.json --compact-runtime
```

### Prefix-map precedence

The path fixture tests all 16 distinct sequences of up to one
`-ffile-prefix-map`, `-fdebug-prefix-map` and `-fmacro-prefix-map`, each with
the same matching source prefix and a distinct replacement. A frozen client
reads the provider's `__FILE__` value. The DWARF oracle reads the path from
`DW_AT_name` in the compilation unit.

GCC 14.2.0 defers the file and debug options. The file map therefore takes
precedence for `__FILE__` whenever present. For the DWARF path, the last
applicable file or debug map wins. This yields six distinct joint outcomes.
Six independently rebuilt representatives reproduce the paths and the
`NO_CHANGE` checker verdict across the reference. [GCC deferred options](https://github.com/gcc-mirror/gcc/blob/releases/gcc-14.2.0/gcc/opts-global.cc)

The canonical-path variant supplies the source through a symlink and uses
the real directory as the map prefix. In the nine builds, GCC applies the
mapping when `-fcanon-prefix-map` precedes the map option. The four joint
outcomes need four representatives.

```sh
python -m abiforge.run.prefix_map_options /tmp/prefix-maps-full.json
python -m abiforge.run.prefix_map_options /tmp/prefix-maps-compact.json --compact
python -m abiforge.run.prefix_map_options /tmp/canon-prefix-full.json --canonical
python -m abiforge.run.prefix_map_options /tmp/canon-prefix-compact.json --canonical --compact
```

### Inline visibility and GNU-unique storage

The reference crosses all four `-fvisibility` values, inline visibility,
GNU-unique binding, and `-O0/-O2`. A native client loads the original and
replacement DSOs in each of two fresh processes. The replacement is loaded
with `RTLD_LOCAL` in both. The original uses `RTLD_LOCAL` in one process and
`RTLD_GLOBAL` in the other. The client checks both release markers, compares
the static object addresses, and writes through the original's address to
verify whether the replacement sees the value.

| Replacement static binding | Original loaded locally | Original loaded globally |
|---|---|---|
| Default, `STB_GNU_UNIQUE` | Shares storage | Shares storage |
| Default, `STB_WEAK` | Separate storage | Shares storage |
| Protected, either binding | Separate storage | Separate storage |
| Hidden or internal | Separate storage | Separate storage |

`-fvisibility-inlines-hidden` removes the inline function's dynamic export
and leaves the static object's binding intact at default visibility. This
gives nine joint ELF and checker observations across the 32 builds. Nine
independently rebuilt profiles preserve the exports, attributed findings,
and client results. The client projection needs three profiles, one per
pair of loading outcomes. The ELF oracle reads both binding and visibility.
A protected GNU-unique export retains its binding and uses separate storage
in the replacement. The ELF and client scope is GCC on x86-64 Linux
with glibc and a trivially initialized static object.

```sh
python -m abiforge.run.inline_storage_options /tmp/inline-storage-full.json
python -m abiforge.run.inline_storage_options /tmp/inline-storage-compact.json --compact
```

### Driver stage selection

The reference supplies a shared-library link request and checks all 65
ordered subsets of `-E`, `-S`, `-c` and `-fsyntax-only`, with each option
present at most once. Each invocation sees both valid C++ and C++ whose
preprocessing tokens are valid but whose syntax the compiler rejects.

| Representative | Valid source output | Malformed source output | Reference flag orders |
|---|---|---|---:|
| `-E` | Preprocessed text | Preprocessed text | 49 |
| `-fsyntax-only` | No artifact, success | Rejected | 11 |
| `-S` | Assembly | Rejected | 3 |
| `-c` | Relocatable ELF | Rejected | 1 |
| Shared link with no stop option | Shared ELF | Rejected | 1 |

The listed order is GCC's precedence for this fixture regardless of
argument order. The runner continues every emitted valid intermediate to
a shared ELF, then runs the frozen client and checks the ABI verdict.
All 54 valid-source invocations that emit artifacts reach the same client result and
`NO_CHANGE` verdict after continuation. Five profiles are necessary for
the five distinct initial results. The compact run rebuilds one of each.

```sh
python -m abiforge.run.compiler_driver_stages /tmp/driver-stages-full.json
python -m abiforge.run.compiler_driver_stages /tmp/driver-stages-compact.json --compact
```

### Intermediate files and assembler transport

The reference crosses each of the five effective driver stages with all
65 ordered subsets of `-pipe`, `-save-temps`, `-save-temps=cwd` and
`-save-temps=obj`. Each flag appears at most once. Each profile builds
valid and syntactically malformed C++ from `src/` with an explicit
output in `out/`. The runner checks GCC's executed `-v` stage commands,
the filenames and contents left on disk, and the compiler exits.

For this command shape, the last explicit location selects the directory.
Bare `-save-temps` keeps that selection and defaults to `out/` when there
is no explicit location.
With `-pipe` alone, GCC streams assembly to the assembler in object and
link modes. Any retention option overrides that transport with a warning.
On the malformed compile, a retained assembly file contains only the
initial file directive. Syntax-only mode retains preprocessed text and an
empty auxiliary file when retention is enabled.

The 325 profiles produce 25 distinct joint observations. The reference
continues 260 valid primary artifacts to shared libraries, then checks
each with the frozen client and the ABI checker. The independently
rebuilt compact schedule reproduces the corresponding full observations.

```sh
python -m abiforge.run.compiler_intermediate_files /tmp/intermediate-full.json
python -m abiforge.run.compiler_intermediate_files /tmp/intermediate-compact.json --compact
```

### Dependency output and shared linking

The reference checks 587 ordered flag profiles for `-M`, `-MM`, `-MD`,
`-MMD`, and an optional `-MF` path in its joined or separate spelling.
Each profile uses both valid and syntactically malformed C++, with one
local fixture header and one fixture header supplied through `-isystem`.
The oracle reads the actual depfile target and prerequisite list and
identifies the primary output by its contents.

`-MM` and `-M` stop before syntax analysis and control whether the
system header enters the rule. `-MMD` and `-MD` retain a depfile even when
the compiler rejects the malformed source. With a dependency-only option
and a sidecar option together, the compiler can write the rule to
`provider.d` and leave an empty `provider.so`. An explicit `-MF` controls
the rule's destination and requires a dependency mode.

The full run produced 12 distinct observations across exits, primary
outputs, dependency destinations and prerequisites. Its 25 linked ELF
providers ran the frozen client and produced no ABI findings. The 12
independently rebuilt representatives reproduced the corresponding full
observations, including both client and checker results when a link ran.

```sh
python -m abiforge.run.compiler_dependency_options /tmp/dependency-full.json
python -m abiforge.run.compiler_dependency_options /tmp/dependency-compact.json --compact
```

### Make rule generation

The rule campaign fixes the `-MF` destination and crosses each of `-M`,
`-MM`, `-MD` and `-MMD` with all ordered subsets of `-MG`, `-MP`, `-MT`
and `-MQ`, using each decorator at most once. The 260 profiles each run
with a generated header present and absent. GNU Make queries the emitted
rules with built-in rules disabled. The quoted target contains a space,
`#` and `$`, so the check exercises Make's interpretation of those bytes.

`-MG` adds the missing header as a prerequisite in dependency-only modes.
Make reports the absence of a rule for that header until `-MP` adds an
empty rule. GCC rejects `-MG` in the sidecar modes even with the header
present. For the tested operands, GCC emits the `-MT` target before the
escaped `-MQ` target in both argument orders.

The reference made 412 GNU Make queries and checked all 32 linked ELF
providers with the frozen client and checker. The 49 distinct joint
observations require 49 representatives. An independently rebuilt
compact run reproduces all observations, including the Make error and
the driver rejections.

```sh
python -m abiforge.run.compiler_dependency_rules /tmp/dependency-rules-full.json
python -m abiforge.run.compiler_dependency_rules /tmp/dependency-rules-compact.json --compact
```

### Macro definitions and forced headers

The reference checks all 326 ordered subsets of five concrete inputs
`-DABI_LEVEL`, `-DABI_LEVEL=2`, `-UABI_LEVEL`, `-imacros macros.hpp`
and `-include force.hpp`. Each input appears at most once. Each order
runs with and without `-Werror`, for 652 profiles.

GCC applies the command-line definitions and undefinition in argument
order, then reads the macro file before the forced include in either
argument order. The macro file's definition survives and its declarations
are discarded. The forced include exposes the level it saw and sets the
level used to select the provider's export. An intervening `-U` prevents
redefinition. A later `-U` or header can replace a definition after the
warning has already been emitted. `-Werror` rejects the shared-library
build in those cases.

The runner records preprocessed tokens, compiler exits and diagnostics,
stripped ELF bytes and exports, and the unchanged client's runtime result.
The client identifies the loaded provider before attempting its original
import. The checker identifies the lost import as a removal or likely
rename. The 24 compact profiles reproduce all distinct outcomes.
A baseline-and-single-flag sweep reaches five of those outcomes.

```sh
python -m abiforge.run.compiler_macro_options /tmp/macros-full.json
python -m abiforge.run.compiler_macro_options /tmp/macros-compact.json --compact
```

### Header search and dependency classification

The reference checks all 326 ordered subsets of `-Inormal`, `-Isystem`,
`-isystem system`, `-iquote quote` and `-idirafter after`. Each input
appears at most once. Each order builds three sources with the same
header basename. One uses angle brackets, one uses quotes without a
local header, and one uses quotes with a local header.

Quoted includes search the source directory and `-iquote` before the
shared chain. Among the supplied directories, the shared chain searches
`-I`, `-isystem` and `-idirafter` in that order. GCC searches a directory
listed under both `-I` and `-isystem` as a system directory. The runner
reads the selected path from GCC's `-H` trace and compares depfiles from
`-MD` and `-MMD`. The same header and ELF bytes can yield different
prerequisites when GCC classifies the directory differently.

The 10 compact profiles reproduce the complete 326-profile observations.
The reference checks 978 source and argument combinations, each in both
dependency modes. Its 975 successful pairs produce byte-identical
providers. The frozen client returns the selected header's value and
the checker attributes the added ELF export to that header. The three
remaining pairs reject the missing include.

```sh
python -m abiforge.run.compiler_include_search /tmp/include-full.json
python -m abiforge.run.compiler_include_search /tmp/include-compact.json --compact
```

### Header and linker sysroots

The reference compares all 326 ordered subsets of `--sysroot=driver-root`,
`-isysroot header-root`, `-nostdinc`, and the two rooted `-I` spellings
`-I=/abiforge-sysroot-fixture-include` and
`-I$SYSROOT/abiforge-sysroot-fixture-include`. Each input appears at most
once. Every order checks a header that is present or absent in the
explicit directory, plus a separate archive link from a prebuilt object.

In this native GCC fixture, `-isysroot` chooses the header root when both
selectors appear. Both forms of rooted `-I` expand against that header
root. With `-nostdinc`, the rooted directory still works when the header
is present, and implicit `usr/include` can no longer supply a fallback.
The separate link resolves an actual archive with GNU ld, using
`--sysroot` for the `-L=` search. The explicit archives, native fallback
and `-nostdlib` isolate that lookup from the system runtime.

Across the full reference, 360 of 652 preprocessing attempts produce
usable output and all 326 archive links succeed. The runner builds each
successful preprocessed source with native flags and checks ELF bytes,
exports, the frozen client and attributed checker results. All those
observations and both missing-header diagnostics require 12 profiles.
An independent compact run verifies the 12 representatives.

```sh
python -m abiforge.run.compiler_sysroot_options /tmp/sysroots-full.json
python -m abiforge.run.compiler_sysroot_options /tmp/sysroots-compact.json --compact
```

### Concrete GCC 14.2 C dialects

The 2,342-profile C reference uses the pinned GCC 14.2.0 help inventory of 28
explicit standards and both ANSI spellings. It tries every
ordered pair of dialect and inline switches, including repeated
switches. Further profiles exercise both orders of the inline
switches around each dialect, compatibility warning selectors and
severity groups, and the ignored parameterless-variadic selector.

Each profile records the edition and inline macros, whether
`typeof` parses, and the compiler's diagnostic messages. GNU89
inline semantics omit the `extern __inline__` export. ISO inline
semantics emit it, including in strict C23. C90 and C95 reject
an explicit `-fno-gnu89-inline` unless a later switch restores
GNU inline mode. The positive `-Wc11-c2x-compat` alias emits the
same diagnostic as `-Wc11-c23-compat`. Passing the alias to
`-Werror=` or `-Wno-error=` causes an option error.

The object and shared library preserve exact ELF bytes and the
linked export list. A frozen client first calls a stable release
marker, then calls the inline export through lazy binding. The
runner records both binding outcomes and checks that AbiCheck
attributes a missing export to the old client's symbol. The
compatibility and `typeof` sources compile independently of the
provider, which keeps source refusals distinct from linker
outcomes.

GCC accepts 2,148 providers and refuses 194 profiles at option
validation. The complete diagnostics, ELF bytes and outcomes
require 87 profiles. Compilation outcomes, exact ELF and client
and checker results require 22. Both schedules rebuild one
representative per distinct reference observation.

```sh
python -m abiforge.run.compiler_c_dialects /tmp/c-dialects-full.json
python -m abiforge.run.compiler_c_dialects /tmp/c-dialects-compact.json --reference /tmp/c-dialects-full.json
python -m abiforge.run.compiler_c_dialects /tmp/c-dialects-artifacts.json --reference /tmp/c-dialects-full.json --artifacts
```

### Concrete GCC 14.2 C++ dialects

GCC 14.2.0 advertises 28 concrete `-std=c++*` and `-std=gnu++*`
spellings in this inventory. The reference includes all of them and
`-ansi`, covering the default, each single selector and all 812 ordered
pairs of distinct selectors. The runner confirms the concrete list
against the live help inventory before starting the 842-profile replay.

The rightmost selector determines `__cplusplus`, `__STRICT_ANSI__` and
`__cpp_char8_t`. A separate parser probe checks that GNU `typeof` is
accepted in the GNU dialects and rejected in the ISO dialects. These
observations require 14 representatives in the fixture.

The provider exposes an overload whose parameter is `char` through C++17
and `char8_t` starting at C++20. The reference checks every provider's
stripped ELF bytes and exports, both previously built clients, and both
checker comparisons. Those observations fall into two classes, so two
representatives suffice for an ABI-only replay of this fixture. The
independently rebuilt 14-profile run preserves both scopes.

```sh
python -m abiforge.run.compiler_cxx_dialects /tmp/cxx-dialects-full.json
python -m abiforge.run.compiler_cxx_dialects /tmp/cxx-dialects-compact.json --compact
```

### Explicit C++ features and conversion diagnostics

The grammar reference crosses C++17 and C++20 ISO and GNU modes with
five ordered settings each for `-fchar8_t`, `-fgnu-keywords` and
`-foperator-names`. Each feature can be left at its default, explicitly
enabled or disabled, or set twice in either order. The reference places
the feature flags before and after the standard selector, with one
profile per standard when the feature list is empty. This gives 996
command profiles. The runner checks three preprocessor macros and
parses independent uses of `char8_t`, `typeof` and `and`.

Explicit settings govern in either position relative to `-std`, and the
last setting of a feature wins. For example, `-fgnu-keywords` permits
`typeof` while `__STRICT_ANSI__` remains defined in ISO C++17. Changing
`-fchar8_t` changes the exported parameter type and which frozen client
can bind. The 32 joint observations include two ABI classes, each
verified against exact ELF bytes and the checker for both clients.

The conversion reference crosses the same four standards with five
settings each for the permissive switch and warning promotion, for
100 profiles. An invalid conversion from `int` to `int*` gives an error
by default, a warning with `-fpermissive`, and an attributed error with
`-fpermissive -Werror`. The last of `-Werror` and `-Wno-error` governs
promotion. The compact replay retains three outcomes. The accepted
providers expose the conversion function and run a frozen client of the
stable export.

```sh
python -m abiforge.run.compiler_cxx_features /tmp/features-full.json
python -m abiforge.run.compiler_cxx_features /tmp/features-compact.json --compact
python -m abiforge.run.compiler_cxx_features /tmp/permissive-full.json --permissive
python -m abiforge.run.compiler_cxx_features /tmp/permissive-compact.json --permissive --compact
```

### x86-64 long-double formats

The reference checks all 326 ordered subsets of five GCC options.
The final format selector among `-mlong-double-64`, `-mlong-double-80`
and `-mlong-double-128` chooses binary64, x87 extended precision, or
IEEE binary128. The final storage selector either keeps native
`-m128bit-long-double` storage or selects `-m96bit-long-double`, which
this x86-64 target rejects.

Each build measures the preprocessor's size, mantissa and exponent,
reads the DWARF floating-point type and record layout, and verifies the
argument and result locations in the compiled `ld_echo`. A frozen x87
client compares its own layout and format against the provider through
an integer-only interface. It calls the floating-point function only
when the reported formats match.

The 171 successful builds and 155 target rejections reduce to four
profiles. The 80-bit and binary128 formats have the same 16-byte DWARF
type and record layout in this fixture. The 80-bit implementation
takes the argument from the stack and returns through x87, while
binary128 uses XMM0. The old client identifies that mismatch.
On this fixture, the DWARF-backed checker reports `LONG_DOUBLE_ABI_CHANGED`
for the 64-bit replacement and `NO_CHANGE` for the equal-sized
binary128 replacement. All stripped comparisons report `NO_CHANGE`.

```sh
python -m abiforge.run.compiler_long_double /tmp/long-double-full.json
python -m abiforge.run.compiler_long_double /tmp/long-double-compact.json --compact
```

### GCC x86 multilib modes

The 512-profile reference covers C11 and C++17 with GCC 14.2.0 on GNU/Linux
x86-64. The compiler and linker independently receive zero to three distinct
selectors from `-m32`, `-m64`, and `-mx32`, in every order. Each stage has
16 possible orders. GCC's predefined macros and driver traces establish the
selected data model, assembler mode and GNU BFD linker emulation.

| Selected mode | ELF class | ELF machine | Size of the fixture record |
|---|---|---|---:|
| `-m32` | ELF32 | `EM_386` | 20 bytes |
| `-m64` | ELF64 | `EM_X86_64` | 32 bytes |
| `-mx32` | ELF32 | `EM_X86_64` | 24 bytes |

All 512 profiles produce relocatable objects. GNU ld rejects the 340 profiles
whose compile and link modes disagree. The other 172 link both the original
and reordered libraries. AbiCheck reports both changed field offsets in those
172 profiles. Public comparisons of the original layout across modes also
report the machine change between i386 and x32 and the ELF class change
between LP64 and x32.

The runner links one frozen client per mode with a single provider dependency
and no C runtime. An independent static executable probes each mode's kernel
support, and the runner records the dynamic interpreter's presence separately.
In the measured environment the `-m64` clients exit 24 with the original
provider and 34 with the reordered provider in all 72 matching profiles.
The `-m32` and `-mx32` probes and client launches return `ENOEXEC`.

Eighteen independently rebuilt profiles reproduce all 512 reference
observations, including tool selection, exact objects and libraries, linker
diagnostics, client outcomes, and checker findings. Each combination of
language, compile mode and link mode has a distinct observation.

```sh
python -m abiforge.run.compiler_multilib /tmp/multilib-full.json
python -m abiforge.run.compiler_multilib /tmp/multilib-compact.json --compact
```

### GCC x86 code width and address modes

The 1,108-profile GCC 14.2.0 reference pairs 277 C11 compiler orders with
four link selectors. Compiler orders choose zero, one, or two distinct
machine selectors from `-m16`, `-m32`, `-m64`, and `-mx32` and zero,
one, or two distinct values of `-maddress-mode=`. The reference covers
every ordering within each family and every interleaving of those orders.
The linker receives one of the four machine selectors.

GCC rejects 392 profiles at the compiler for an address mode unsupported
by the selected machine mode. GNU ld rejects 465 more profiles for
incompatible ELF inputs. The remaining 251 link both provider layouts.
`-m16` and `-m32` both produce ELF32 i386 objects and select the same
linker emulation. For this fixture, `-m16` emits `.code16gcc` and a
`R_386_GOT32` table relocation. The `-m32` version emits
`R_386_GOT32X`. In x32, short and long addressing use 32-bit and 64-bit
registers respectively to load the table address. GNU readelf and objdump
confirm the corresponding `R_X86_64_GOTPCRELX` and
`R_X86_64_REX_GOTPCRELX` relocations and instruction bytes.

AbiCheck reports both field offsets in every linked layout change.
Public comparisons of the unchanged layout return `NO_CHANGE` across
i386 code widths and across the x32 address modes. The frozen LP64 client
observes the changed layout in all 39 LP64 profiles, with exit values 29
and 43. The i386 and x32 launches return `ENOEXEC` in the measured
environment. Execution of the 72 `-m16` providers requires a 16-bit
code segment and is outside the GNU/Linux client experiment.

Twenty-four independently rebuilt profiles preserve GCC settings,
planned tool routes, exact assembly and ELF, stage-specific rejections,
client outcomes, and checker findings. Seventeen suffice for artifacts
and outcomes with the driver settings and planned routes omitted.
Both projections match all reference rows and have distinct observations
for every representative.

```sh
python -m abiforge.run.compiler_x86_addressing /tmp/x86-addressing-full.json
python -m abiforge.run.compiler_x86_addressing /tmp/x86-addressing-compact.json --compact
python -m abiforge.run.compiler_x86_addressing /tmp/x86-addressing-artifacts.json --artifacts
```

### GCC x86 code models and large data

The 1,456-profile GCC 14.2.0 reference crosses the default code model,
each advertised `-mcmodel=` value and both orders of every distinct pair
with eight PIC and PIE profiles. Those profiles include the default, each
of `-fpic`, `-fPIC`, `-fpie`, `-fPIE`, and `-fno-pic`, and both orders
of `-fPIC` and `-fno-pic`. The 1,040 LP64 profiles include the default
data threshold, 31, 32, and both orders of the two explicit levels.
The 208 i386 and 208 x32 profiles use the default threshold.

Two 32-byte data objects distinguish section assignment at the threshold.
In the medium model, threshold 31 places the initialized and zero-filled
objects in `.ldata` and `.lbss`. Threshold 32 leaves them in `.data` and
`.bss`. Without PIC, GNU ld accepts the former with `DT_TEXTREL` and
rejects the latter's `R_X86_64_32S` reference. The large PIC model uses
`R_X86_64_GOT64` for data and `R_X86_64_PLTOFF64` for the external call.

The compiler rejects 690 profiles and GNU ld rejects 140 more. Of the 626
linked profiles, 104 carry `DT_TEXTREL`. AbiCheck detects both reordered
fields in every linked profile. Its public workflow reports `NO_CHANGE`
for the same layout across the medium threshold boundary and `BREAKING`
for the layout change in both large PIC and medium non-PIC providers.
The frozen LP64 client confirms the swap in all 550 linked LP64 profiles.
The 76 i386 and x32 client launches return `ENOEXEC` in the measured
environment.

Seventy-nine independently rebuilt profiles preserve compiler settings
and macros, exact ELF, section and relocation details, diagnostics, client
outcomes, and checker findings. Twenty-nine suffice for the artifacts and
outcomes alone. Both schedules match every reference row and every
representative has a distinct observation within its projection.

```sh
python -m abiforge.run.compiler_code_models /tmp/code-models-full.json
python -m abiforge.run.compiler_code_models /tmp/code-models-compact.json --compact
python -m abiforge.run.compiler_code_models /tmp/code-models-artifacts.json --artifacts
```

### GCC x86-64 stack options

The 914-profile GCC 14.2.0 reference crosses the red-zone and realignment
switches with incoming and preferred stack boundaries in a C11 LP64 fixture.
The 900-profile grid uses the default, both spellings and both orders for each
boolean switch. Each boundary uses the default, values 3, 4, and 5, and both
orders of 3 and 5. The other 14 profiles cover values 6 through 12 for each
boundary individually. Four controls verify compiler refusals at 2 and 13.

The runner queries the compiler settings and disassembles the objects and
libraries. The default leaf accesses its buffer below the stack pointer.
With `-mno-red-zone` the same leaf allocates an 88-byte frame and uses no
locations below the stack pointer. The vector probe emits 16-byte alignment
with `-mstackrealign`. The frozen client aligns each entry independently.
An assembly callee reports the seventh integer argument and the actual
pre-call stack pointer modulo 4096, so the preferred alignment is checked
through the outgoing call at every tested boundary.

All 914 profiles link and run. The client sees both record layouts and
receives the same seventh argument in each. AbiCheck reports both reordered
field offsets in every profile. Its public workflow reports `NO_CHANGE`
when red-zone use or realignment changes with the original layout, and
`BREAKING` when the realigned provider changes layout.

Seventy-eight independently rebuilt profiles preserve GCC settings, exact
ELF, instruction observations, client results and checker findings.
Twenty-five suffice for the artifacts and outcomes alone. Both schedules
match all 914 reference rows and every representative has a distinct
observation within its projection.

```sh
python -m abiforge.run.compiler_stack_options /tmp/stack-options-full.json
python -m abiforge.run.compiler_stack_options /tmp/stack-options-compact.json --compact
python -m abiforge.run.compiler_stack_options /tmp/stack-options-artifacts.json --artifacts
```

### GCC x86-64 call frames and bridge helpers

The 1,113-profile GCC 14.2.0 reference covers six x86-64 C11 option
families. Its 729-profile grid uses the default and both spellings of
outgoing argument accumulation, push arguments, MS-to-SysV save and restore
helpers, stack argument probes, general frame-pointer omission, and
leaf-only frame-pointer omission. Each family also runs in both conflicting
orders across all explicit selections of the other five families, adding
384 profiles.

Disassembly distinguishes six pushes for the two calls with nine arguments
from six writes into outgoing stack slots. With `-fno-omit-frame-pointer`
and `-momit-leaf-frame-pointer`, the caller retains its frame pointer and
the leaf omits it. The MS-to-SysV bridge saves registers inline by default.
With `-mcall-ms2sysv-xlogues`, the object references save and restore
helpers that GNU ld resolves from libgcc. The frozen client verifies
the complete contents of XMM6 and XMM15 and the RDI and RSI markers
across the bridge. It also verifies the nine-argument calls, the leaf,
and the large stack frame.

All 1,113 profiles compile. The 435 profiles with stack argument probing
leave `___chkstk_ms` unresolved under the Linux x86-64 link, which requires
definitions for every symbol. In 177 of those profiles GCC warns when
accumulation was explicitly disabled and then enables it. The other 678
profiles link and run. The client sees the record swap in every linked
profile and AbiCheck reports both moved fields. Public comparisons of the
same layout return `NO_CHANGE` across outgoing argument policies and
across inline and libgcc bridge saves. Changing the layout with bridge
helpers enabled returns `BREAKING`.

Forty-eight independently rebuilt profiles preserve the GCC settings and
warnings, exact ELF, frame and helper evidence, link outcomes, client
results and checker findings. Twenty-two suffice for the artifacts and
outcomes alone. Both schedules match every reference row and every
representative has a distinct observation within its projection.

```sh
python -m abiforge.run.compiler_call_frames /tmp/call-frames-full.json
python -m abiforge.run.compiler_call_frames /tmp/call-frames-compact.json --compact
python -m abiforge.run.compiler_call_frames /tmp/call-frames-artifacts.json --artifacts
```

### GCC x86-64 stack checks and page probes

The 1,108-profile GCC 14.2.0 reference crosses the default, generic and
specific stack checks with default or enabled stack-clash protection and
every admitted probe-interval exponent (10–16) and guard-size exponent
(12–30), including omitted parameters. It runs every advertised
`-fstack-check` spelling and the disabling aliases, ordered pairs of check
selectors, opposing clash selectors, and both orders of numeric overrides
at the probe-interval endpoints and the fixture's guard thresholds. Four
separate controls verify rejection immediately outside the parameter ranges.

GCC warns in 351 profiles that clash protection disables stack checking.
Disassembly distinguishes the generic check's dynamic frame from the
specific check's probe sequence. The clash protection probes track the
selected interval. The guard threshold can change the prologue even
when the stack adjustment is shorter than the interval and emits no
probe write. The two frame sizes are 16 KiB and 128 KiB.

The frozen client checks four array access results and observes the
layout change from 24 to 34 in every profile. AbiCheck identifies both
field offsets. The public CLI reports `NO_CHANGE` for equal layouts with
different probe settings and `BREAKING` for the reordered layout.

The 665-profile schedule preserves the numeric settings and warnings
with the artifacts and outcomes. The 17-profile schedule preserves
exact ELF, disassembly, frozen-client observations and checker findings.
In each projection, independently built representatives reproduce the
whole reference and differ pairwise.

```sh
python -m abiforge.run.compiler_page_probes /tmp/page-probes-full.json
python -m abiforge.run.compiler_page_probes /tmp/page-probes-compact.json --compact
python -m abiforge.run.compiler_page_probes /tmp/page-probes-artifacts.json --artifacts
```

### GCC x86-64 stack-canary selection

The 1,260-profile GCC 14.2.0 reference covers the default, regular,
strong, all, explicit and disabled stack protectors. The fixture uses
fixed arrays of seven and eight bytes, a variable-length array, an
address-taken scalar, two functions without local arrays, and a function
with `no_stack_protector`. One function without an array requests
protection with `stack_protect`.

The bounded reference tests the default `ssp-buffer-size`, every value
from 6 through 10 and the accepted endpoints 1 and 65536. It crosses
these choices with the six modes and individual warning selectors,
checks all ordered pairs of distinct warning selectors at the default
threshold, and all ordered pairs of distinct explicit modes at default,
7 and 9. It also tests reordered parameter overrides and warning
triples for specific error promotion, general promotion and suppression.
Five separate controls verify that GCC rejects 0, 65537 and the three
unsupported per-mode `-fno-stack-protector-*` spellings.

Disassembly and relocations identify every instrumented function.
Regular protection changes at the seven- and eight-byte boundaries.
Strong also protects the address-taken scalar. Explicit protects the
annotated function, and even all respects `no_stack_protector`. With
`-Wstack-protector`, GCC can warn about local variables in the
variable-length array function while still emitting a canary for that
function. Compilation succeeds in 1,112 profiles, 140 of them with
warnings. Promotion rejects the other 148 profiles before any provider
is produced.

Both libraries are checked in every accepted profile. The frozen client
verifies seven safe call results and measures the layout change from 24
to 34. The public CLI reports `COMPATIBLE_WITH_RISK` when canary
instrumentation adds a versioned `__stack_chk_fail` import and libc
dependency to the same layout. For the reordered layout it reports
`BREAKING` and identifies both changed field offsets.

The 106-profile schedule preserves queried mode and threshold, warning
diagnostics, outcomes, and exact ELF artifacts. Eight profiles suffice
for artifacts and outcomes. The independent compact builds match all
1,260 rows in their respective projections, and every representative
within each projection is distinct.

```sh
python -m abiforge.run.compiler_stack_canaries /tmp/stack-canaries-full.json
python -m abiforge.run.compiler_stack_canaries /tmp/stack-canaries-compact.json --compact
python -m abiforge.run.compiler_stack_canaries /tmp/stack-canaries-artifacts.json --artifacts
```

### GCC x86-64 canary guard addresses

The 1,486-profile GCC 14.2.0 reference crosses canary instrumentation
with default, TLS and global guard selection, FS and GS register
spellings, signed offsets, and two named TLS guard dependencies. The
offsets include signed 32-bit endpoints and equivalent decimal,
octal and hexadecimal spellings. Ordered cases check selector
precedence, the global override, and both orders of symbol and offset
selection. Twelve separate controls record driver or front-end errors
for invalid guard modes, a missing symbol argument, unsupported base
registers and malformed or out-of-range offsets. GCC still validates
registers and offsets when the global guard would ignore them.

Disassembly and relocations show the default `FS:40`, explicit segment
displacements, segment-relative named addresses, and the global
`__stack_chk_guard` dependency. A named TLS guard takes precedence over
the numeric offset in both orders. The 313 global-guard profiles first
fail strict linking, then link with a hidden initializer backed by
`getrandom`. The 466 named TLS profiles record strict-link refusal and
identify the requested undefined symbol. Both providers link in
66 profiles whose guard displacement has no slot in the fixture.
Those profiles have artifact and checker results and an explicit
unconfigured runtime outcome.

The frozen client runs both layouts in 954 profiles. It uses the system
FS guard and initializes a separate GS region for the configured slots
at offsets −8, 0, 32, 40 and 48. It checks two guard-probe calls and the
layout scores 24 and 34. AbiCheck identifies both changed field offsets
whenever providers link. In the public workflow the configured GS
variant with equal layout is `NO_CHANGE`. The initialized global variant
with equal layout is `COMPATIBLE_WITH_RISK` because of initializer and
runtime changes. The reordered global layout is `BREAKING`.

The 720-profile schedule preserves queried settings, exact ELF,
link diagnostics, and runtime and checker outcomes. The 20-profile
schedule preserves the artifact and outcome projection. Each
independently built schedule matches every reference row in its
projection, and its representatives differ pairwise.

```sh
python -m abiforge.run.compiler_canary_guards /tmp/canary-guards-full.json
python -m abiforge.run.compiler_canary_guards /tmp/canary-guards-compact.json --compact
python -m abiforge.run.compiler_canary_guards /tmp/canary-guards-artifacts.json --artifacts
```

### GCC x86-64 split stack and stack limits

The 864-profile GCC 14.2.0 reference crosses split-stack selection
with the stack-check spellings and stack limits. It covers register
limits in R14 and R15 including their percent-prefixed spellings, two
symbolic limits, both orders of explicit toggles, and precedence among
distinct selectors. The bare advertised `-fstack-limit` produces a
front-end refusal in 30 profiles. `-fno-stack-limit` is accepted and
preserves an explicit register or symbol limit in either order.

The object inspection records both split-stack notes, segment guard
instructions, and relocations to `__morestack` and
`__morestack_allocate_stack_space`. A function marked
`no_split_stack` has no split prologue. GCC emits limit traps in
dynamic frames and under generic checking also in both static frame
functions. The 258 symbolic-limit profiles fail strict linking with
the selected undefined symbol. Two controls verify the dependencies
exposed by strict linking with the GCC runtime omitted and with only
its static archive. The latter exposes the unwind and personality
imports.

The frozen client runs both providers in 576 profiles with bounded
R14 and R15 limits and verifies four function results plus the layout
scores 24 and 34. A separate execution control observes 24 bounded
frames and a sum of 600. With split stack and a 1 MiB soft limit it
observes an additional segment. With an 8 MiB contiguous stack it
observes the same sum within the initial stack region. A shallow
contiguous control also runs at the 1 MiB limit.

AbiCheck reports both reordered field offsets for every linked pair.
In the public workflow the register limit alone is `NO_CHANGE`,
split-stack runtime dependencies for the same layout are
`COMPATIBLE_WITH_RISK`, and the reordered split-stack layout is
`BREAKING`. The independently rebuilt 32-profile schedule preserves
the compiler settings with exact artifacts and outcomes. The
31-profile schedule preserves the artifact and outcome projection.
Each schedule matches the whole reference in its projection and its
representatives differ pairwise.

```sh
python -m abiforge.run.compiler_stack_segments /tmp/stack-segments-full.json
python -m abiforge.run.compiler_stack_segments /tmp/stack-segments-compact.json --compact
python -m abiforge.run.compiler_stack_segments /tmp/stack-segments-artifacts.json --artifacts
```

### GCC x86-64 CET and LTO agreement

The 499-profile native reference crosses the GCC 14.2.0
`-fcf-protection` selectors with `-mmanual-endbr` and `-mshstk`. It
checks ordered selector pairs, ordered enable and disable flags, and
three-selector interactions. The branch and return bits accumulate,
and `none` clears those two bits. The `check` bit can coexist with
them in `__CET__`. Two controls confirm driver rejection of
`-fno-cf-protection` and an unknown level.

Macro queries, GNU properties and disassembly verify IBT, SHSTK and
the instructions emitted for the three entry-point attributes.
`-mmanual-endbr` leaves the landing pad on the explicitly opted-in
entry. `-mshstk` enables the independent `__SHSTK__` macro and the
read-only shadow-stack pointer instruction in the object. The runtime
fixture checks ordinary calls and layout evidence.

The 162-profile slim LTO reference crosses nine ordered input
sequences for each translation unit with ordinary and checked links.
The fixture pins the empty selector sequence to `-fcf-protection=none`
on every GCC build. The empty sequence and explicit `none` serialize
identically, as do the bare selector and explicit `full`.
It compares exact serialized option sections, the GCC linker plugin
invocation, final GNU properties, and the exact linked ELF. Input
object hashes stay in the receipt as provenance because GCC embeds
working directories in the serialized IR.
With an ordinary link, landing pads follow the first input's branch
mode, and the GNU property retains the feature bits common to the
inputs in this fixture. With `-fcf-protection=check`, GCC compares the
first serialized mode of the first input with the selectors in the
second input. In particular, `full` and the sequence `branch`,
`return` both produce native bits 3 and can trigger an ordered
mismatch diagnostic. Checked linking succeeds in 13 profiles and
refuses the remaining 68. All 81 ordinary links succeed.

The frozen client runs both layouts for each linked pair. The public
comparison reports the addition of the IBT property with equal
layouts as `COMPATIBLE`, and both reordered field offsets as
`BREAKING`. The native schedules reduce 499 profiles to 32 with
compiler settings and 12 with artifacts and outcomes. The LTO
schedules reduce 162 to 98 with compiler inputs and 26 with exact
linked ELF and outcomes. Independently built representatives match
every reference row in their projection and differ pairwise.

```sh
python -m abiforge.run.compiler_cet /tmp/cet-native-full.json
python -m abiforge.run.compiler_cet /tmp/cet-native-compact.json --compact
python -m abiforge.run.compiler_cet /tmp/cet-native-artifacts.json --artifacts
python -m abiforge.run.compiler_cet /tmp/cet-lto-full.json --lto
python -m abiforge.run.compiler_cet /tmp/cet-lto-compact.json --lto --compact
python -m abiforge.run.compiler_cet /tmp/cet-lto-artifacts.json --lto --artifacts
```

### GCC x86-64 indirect branch and return hardening

The 1,041-profile GCC 14.2.0 reference crosses the indirect-branch
and function-return modes `keep`, `thunk`, `thunk-inline` and
`thunk-extern` with register selection and the CS prefix. It covers
default and explicit states, ordered selector and toggle overrides,
and explicit modes crossed with the large code model and CET branch,
return and full protection.

The fixture checks register and memory callback operands, a callback
in an extended register, and separate return sites. Disassembly
identifies the compiler-generated inline instructions and the CS
prefix on the extended-register thunk call. Object relocations and
symbol tables distinguish emitted hidden thunks from external
references. The preprocessor and ELF properties independently record
the code model and CET mode.

GCC rejects 336 profiles for incompatible code-model or CET
combinations. GNU ld refuses 279 other profiles under strict linking
and identifies the missing external thunks. In the 426 linked
profiles, the frozen client checks four calls and the layout scores
24 and 34. AbiCheck detects both reordered offsets. The public CLI
reports `NO_CHANGE` for equal layouts with hidden thunks and
`BREAKING` for the reordered layout.

The 512-profile schedule preserves queried settings, diagnostics,
and outcomes. The 108-profile schedule preserves exact object and
linked ELF, compiler and linker outcomes, client results and checker
findings. Each independently built schedule reproduces every
reference row in its projection, and its representatives differ
pairwise.

```sh
python -m abiforge.run.compiler_branch_hardening /tmp/branch-hardening-full.json
python -m abiforge.run.compiler_branch_hardening /tmp/branch-hardening-compact.json --compact
python -m abiforge.run.compiler_branch_hardening /tmp/branch-hardening-artifacts.json --artifacts
```

### GCC x86-64 floating evaluation and x87 returns

The 1,140-profile GCC 14.2.0 C11 reference covers all seven
advertised `-mfpmath` values and the three excess-precision styles.
It crosses these with float-store, 80387 and hardware/software
selectors and checks ordered overrides. Additional cases exercise
the x87 return toggle independently of arithmetic selection.

Compiler settings and macros record the effective arithmetic mode.
Disassembly distinguishes the x87 and SSE arithmetic sequences, and
ELF relocations identify software arithmetic. For the same double
inputs the x87 standard-precision client observes 1 for the expression
and 0 after assignment. With fast precision it observes 1 for both.
Adding float-store to that fast profile yields 0 for both. The paired
layout fixture reports both changed field offsets, while the public
CLI reports `NO_CHANGE` for an equal layout using x87 evaluation.

GCC refuses 25 narrow profiles because x87 evaluation is incompatible
with `-fexcess-precision=16`. GNU ld refuses 94 other profiles
under strict linking for undefined software arithmetic helpers. The
frozen narrow client runs in all 1,021 linked profiles. In a separate
fixture, the long-double client verifies 5.75 in 527 profiles. The
remaining extended profiles record compiler refusal for incompatible
precision or for the x87 return required by this ABI. The separate
fixtures preserve the narrow results whenever only the extended
return is refused.

The 96-profile schedule preserves the queried settings and macros
with the full artifact and outcome observations. The 20-profile
schedule preserves exact ELF, diagnostic outcomes, frozen-client
results and checker findings. Both independently built schedules
reproduce every reference row in their respective projections.

```sh
python -m abiforge.run.compiler_fp_evaluation /tmp/fp-evaluation-full.json
python -m abiforge.run.compiler_fp_evaluation /tmp/fp-evaluation-compact.json --compact
python -m abiforge.run.compiler_fp_evaluation /tmp/fp-evaluation-artifacts.json --artifacts
```

### GCC x86-64 floating startup controls

The 860-profile GCC 14.2.0 reference places floating startup flags on
shared libraries and position-independent executables. It covers ordered
subsets and repeated selections of `-mpc32`, `-mpc64` and `-mpc80`,
explicit denormal toggles, fast-math and unsafe-math toggles, and
`-Ofast` versus `-O2`. It also covers simultaneous selections on both
links and `-nostartfiles` on the library link.

Driver traces show that GCC emits the selected precision startup objects
in the order `crtprec32.o`, `crtprec64.o`, `crtprec80.o` regardless of
command-line order. The frozen client reads the x87 precision field and SSE
DAZ and FTZ bits after both links' initializers have run. The executable's
precision initializer runs after the library's, and an executable
`-mno-daz-ftz` leaves the bits enabled if the library already set them.
Explicit `-mdaz-ftz` adds `crtfastmath.o` to either link. In the tested
default configuration `-ffast-math` adds it only to the executable.
`-nostartfiles` suppresses the library's initializer array in this fixture.

The runner verifies each ELF initializer array and checks the exact linked
bytes. The client also measures cancellation at 2²⁴ and 2⁵⁴ with the same
x87 object and adds two subnormals with the same SSE object. Compiling with
the startup switches alone preserves the x87 object bytes. AbiCheck reports
`NO_CHANGE` for the equal-layout library with new initializers and
`BREAKING` with two changed offsets for the reordered layout.

Independent replays reproduce every reference row in their respective
projections. The minimum schedules contain 576 profiles with driver
observations, 258 with exact ELF and outcomes, and six with frozen-client
and checker outcomes. In each projection the representatives give
pairwise distinct observations.

```sh
python -m abiforge.run.compiler_fp_startup /tmp/fp-startup-full.json
python -m abiforge.run.compiler_fp_startup /tmp/fp-startup-compact.json --compact
python -m abiforge.run.compiler_fp_startup /tmp/fp-startup-artifacts.json --artifacts
python -m abiforge.run.compiler_fp_startup /tmp/fp-startup-runtime.json --runtime
```

### GCC x86-64 floating contraction and FMA3

The 896-profile GCC 14.2.0 reference crosses strict and GNU C11,
eight optimization levels, AVX and FMA3 selectors, and all three
`-ffp-contract=` values. It checks both orders for every pair of
distinct ISA selectors at `-O0`, `-O2` and `-Ofast`. It also
checks both orders for every pair of contraction values at all
eight levels with baseline, AVX-only and FMA3 targets.

GCC reports `fast` as the default contraction policy in both
dialects. At `-O2 -mfma` the strict C11 object keeps both
multiply-add witnesses separate while GNU C11 fuses both. Explicit
`on` fuses within an expression even at `-O0`. Explicit `fast`
fuses across the statement boundary at `-O2`, and the volatile
intermediate preserves two operations throughout the domain.
The ordered pair `-mfma -mno-avx` disables FMA3, and reversing
that pair restores it.

A frozen client distinguishes zero from the exact fused result
`-0x1p-54`. The explicit `fma` witness returns the fused result
with either a hardware instruction or the versioned `libm` import.
The runner checks instructions, the dependency and exact ELF bytes.
The public checker reports the removal of the `libm` dependency as
compatible for the equal layout and still reports both field offset
changes for the reordered layout.

The minimum schedules preserve 110 joint observations including
compiler settings, 21 observations including exact ELF, and three
frozen-client and checker outcomes. Each independently built schedule
reproduces all 896 reference rows in its projection. The native
client requires a host with AVX and FMA3.

```sh
python -m abiforge.run.compiler_fp_contraction /tmp/fp-contraction-full.json
python -m abiforge.run.compiler_fp_contraction /tmp/fp-contraction-compact.json --compact
python -m abiforge.run.compiler_fp_contraction /tmp/fp-contraction-artifacts.json --artifacts
python -m abiforge.run.compiler_fp_contraction /tmp/fp-contraction-runtime.json --runtime
```

### GCC numeric warnings and signed overflow

The 2,488-profile GCC 14.2.0 reference measures ordered numeric
warnings in C11 and C++17 at `-O0` and `-O2`. It covers implicit
narrowing and conversion, double promotion, floating equality, sign
conversion, arithmetic conversion, and constant and strict signed
overflow. The domain includes warning and error toggles, the two
orders of parent and member conversion switches, all six
`-Wstrict-overflow=` levels, and signed wrapping and trapping
policies.

`-Werror=conversion` can promote an implied warning in C while
leaving the same conversion unchecked in C++. A prior explicit
`-Wfloat-conversion` keeps that warning at warning severity when
the parent is promoted. A prior `-Wno-error=float-conversion`
alone is overridden by promotion of the parent in this fixture.
Levels four and five emit signed overflow warnings even at `-O0`.
The runner records GCC's diagnostic kind, warning option, source
function and multiplicity. It checks that all 660 rejected profiles
emit no object.

The 1,828 accepted profiles produce paired providers and run the
same frozen numeric client against both layouts. Trapping builds
import the signed arithmetic helpers. A separate client invocation
checks the signed boundary for wrapping and trapping builds.
The wrapping build returns zero from the comparison, and the
trapping build invokes the abort handler. AbiCheck reports
`NO_CHANGE` when only warnings are changed for the equal layout
and `BREAKING` with two offset changes for the reordered layout.

The 92-profile schedule preserves diagnostics, exact ELF, client
results and checker findings. The 13-profile schedule preserves
compilation outcomes, exact ELF and the same client and checker
observations. Each independently built schedule reproduces its
projection of the complete reference, and its representatives have
pairwise distinct observations.

```sh
python -m abiforge.run.compiler_numeric_warnings /tmp/numeric-warnings-full.json
python -m abiforge.run.compiler_numeric_warnings /tmp/numeric-warnings-compact.json --compact
python -m abiforge.run.compiler_numeric_warnings /tmp/numeric-warnings-artifacts.json --artifacts
```

### GCC format warnings and bounded formatting

The 2,144-profile GCC 14.2.0 reference covers C11 and C++17. It
checks group levels, individual format warnings and promotions,
both orders of selected parent and member options, both attribute
suggestion spellings, and the full 0–2 level ranges for overflow
and truncation. The range-warning profiles also run at `-O0`.

With `-Wformat=0`, explicitly promoting `-Wformat-security`
produces a command-level error. With `-Wformat=2`, disabling this
particular warning leaves the nonliteral diagnostic active.
The level-1 overflow and truncation switches diagnose known
excess output. Level 2 also diagnoses a value whose formatted
length can exceed the bound. The receipt preserves GCC's JSON
diagnostics, including notes and source ranges.

The diagnostic translation unit is compile-only. For each successful
profile the runner records its object bytes and builds two separate
providers with a bounded `snprintf` call. A frozen client verifies
the formatted value and both layout results. AbiCheck reports
`NO_CHANGE` for the equal-layout control and `BREAKING`
with both changed offsets for the reordered provider.

GCC refuses 602 profiles, and the other 1,542 produce the diagnostic
object and both providers. The minimum schedule preserving diagnostics,
exact ELF and outcomes has 204 profiles. Five profiles suffice for
compilation outcomes, exact ELF and client and checker results.
The full run records one representative per distinct observation.
The compact commands rebuild those representatives independently and
check them against the complete reference.

```sh
python -m abiforge.run.compiler_format_warnings /tmp/format-warnings-full.json
python -m abiforge.run.compiler_format_warnings /tmp/format-warnings-compact.json --reference /tmp/format-warnings-full.json
python -m abiforge.run.compiler_format_warnings /tmp/format-warnings-artifacts.json --reference /tmp/format-warnings-full.json --artifacts
```

### GCC switch warnings and fallthrough

The 1,720-profile GCC 14.2.0 reference covers C11 and C++17.
It checks enum switches with and without a default, Boolean
and narrow operands, statements before a case label, skipped
initialization, and duplicate branches and conditions. It
replays ordered warning toggles, promotion and demotion, and
the full 0–5 fallthrough level range. The fallthrough profiles
run at both `-O0` and `-O2`.

At levels 0 through 5, the fallthrough fixture emits zero
through five warnings in both languages. The unmarked case
warns at level 1, and increasingly strict levels diagnose the
four comment variants as well. A C++17 or GNU C fallthrough
attribute suppresses the warning at level 5. Specifying
`-Werror=implicit-fallthrough` after level 5 resets the level to
3 in this fixture. The reverse order retains level 5.
The combined spelling `-Werror=implicit-fallthrough=N`
matches the ordered pair of promotion and level selection
in all 24 applicable profiles. The receipt preserves both
GCC's JSON diagnostics and the separate
C++ message for the C-only `-Wjump-misses-init` option.

GCC refuses 563 profiles, and the other 1,157 build two
providers. A frozen client exercises all fixture dispatch
routes and checks the two ABI layout scores. AbiCheck reports
`NO_CHANGE` when only the warning options change for the
equal layout and `BREAKING` with both changed field offsets
for the reordered layout. The minimum schedule preserving
diagnostics, exact ELF and outcomes has 212 profiles. Five
profiles suffice to preserve compilation outcomes, exact ELF,
client results and checker findings. Both schedules rebuild
one representative per distinct observation from the
complete certificate.

```sh
python -m abiforge.run.compiler_switch_warnings /tmp/switch-warnings-full.json
python -m abiforge.run.compiler_switch_warnings /tmp/switch-warnings-compact.json --reference /tmp/switch-warnings-full.json
python -m abiforge.run.compiler_switch_warnings /tmp/switch-warnings-artifacts.json --reference /tmp/switch-warnings-full.json --artifacts
```

### GCC array warnings and allocation thresholds

The 2,668-profile GCC 14.2.0 reference covers C11 and C++17.
It checks direct and intermediate array bounds, array parameter
declarations, array and pointer `sizeof` warnings, and stack
allocation thresholds. It replays ordered enablement, severity,
and threshold selectors. The threshold profiles run at both
`-O0` and `-O2`. For the Fortran-only `-Warray-temporaries`
option, the receipt records the C and C++ applicability messages.

In the compile-only fixture, `-Warray-bounds=1` diagnoses a
direct out-of-range subscript. Level 2 also diagnoses an
out-of-range intermediate pointer. For a VLA bounded at
120 bytes, GCC emits a size warning with threshold 119 at
`-O2`. At threshold 120 the warning for that VLA disappears.
The driver reports 1,000 bytes for `1kB` and 1,024 for
`1KB` and `1KiB`. A 1,010-byte allocation distinguishes
those spellings in the diagnostics.

`-Wno-alloca-larger-than` and `-Wno-vla-larger-than` disable
their respective thresholds. Appending `=127` to either
spelling sets a threshold of 127 bytes. The reference checks
these forms on their own and after an earlier threshold.

GCC refuses 973 profiles and emits objects in the other
1,695. Those profiles also compile and link two separate
providers. A frozen client exercises a bounded VLA and its
out-of-range guards. The checker reports `NO_CHANGE` for an
equal layout with different warnings and `BREAKING` with both
changed offsets for the reordered layout. A 254-profile
schedule preserves diagnostics, exact ELF and outcomes.
Five profiles suffice to preserve compilation outcomes, exact
ELF, client results and checker findings. Both schedules
rebuild one representative per distinct observation from the
complete certificate.

```sh
python -m abiforge.run.compiler_array_warnings /tmp/array-warnings-full.json
python -m abiforge.run.compiler_array_warnings /tmp/array-warnings-compact.json --reference /tmp/array-warnings-full.json
python -m abiforge.run.compiler_array_warnings /tmp/array-warnings-artifacts.json --reference /tmp/array-warnings-full.json --artifacts
```

### GCC flexible array policy

The 1,076-profile GCC 14.2.0 reference covers C11 and C++17.
It replays ordered global policy levels 0–3, the bare and
negative spellings, strict-flex and nested-tail warning
selectors, and related array-bound warning settings.
Compile-only probes record bounds warnings and nested flexible
members independently of the executable provider.

The frozen client measures the bound, nominal structure size
and field offset for `[0]`, `[1]`, `[4]` and `[]` tails.
It also exercises all four field-local override levels on
each fixed extent. In C at `-O2`, successively stricter global
levels give finite object sizes for `[4]`, `[1]` and `[0]`.
An actual flexible member remains unknown. This fixture
returns unknown object sizes in C++ and in C at `-O0`.
The nominal sizes and field offsets stay the same.

The C nested-tail probe can emit a warning or be refused
when that warning is promoted. C++ rejects the nested
declaration even when the warning is disabled. The safe
provider builds in 1,068 profiles, including profiles with
a rejected diagnostic probe.
AbiCheck reports `NO_CHANGE` for equal layouts whose C
object-size results differ and `BREAKING` with both changed
offsets when the layout is reordered. The minimum schedule
that preserves diagnostics, exact ELF and outcomes has 42
profiles. The minimum schedule for compilation outcomes,
exact ELF and results has 15. Each rebuilds one representative
per distinct observation.

```sh
python -m abiforge.run.compiler_flexible_arrays /tmp/flexible-arrays-full.json
python -m abiforge.run.compiler_flexible_arrays /tmp/flexible-arrays-compact.json --reference /tmp/flexible-arrays-full.json
python -m abiforge.run.compiler_flexible_arrays /tmp/flexible-arrays-artifacts.json --reference /tmp/flexible-arrays-full.json --artifacts
```

### GCC structure packing and pragma scope

The 1,474-profile GCC 14.2.0 reference covers C11 and C++17.
It replays every ordered pair of the bare, negative and
numeric packing options, all orders of the three forms
for each numeric limit, and packed-layout warning and severity
selectors. It checks the accepted numeric limits 1, 2, 4, 8
and 16 and records direct refusals for 0, 3 and 32.

The fixture checks nested `#pragma pack` scopes and restoration.
With the bare `-fpack-struct` switch, GCC ignores those pragmas.
With `-fpack-struct=1`, the ordinary structure has the same
layout and a local `#pragma pack(2)` still applies. A trailing
`-fno-pack-struct` can clear the forced mode while retaining
an earlier numeric limit. A `long double` field exposes limits
above the natural alignment of an integer.

The frozen client reads compiled sizes, alignments, field offsets
and a byte at the provider's field offset through a scalar ABI.
The runner separately reads the record sizes and offsets from
DWARF in the object and shared library, and compares each provider
to the matching default-layout baseline with AbiCheck.
The compile-only probe records padding, unaligned-member,
historical-bitfield and pragma diagnostics independently of the
native provider. The provider builds in 1,382 profiles, including
186 with a rejected diagnostic probe. The minimum schedule for
diagnostics, exact ELF and outcomes has 128 profiles. The minimum
schedule for compilation outcomes, exact ELF and results has 31.
Both rebuild one representative per distinct observation from the
complete certificate.

```sh
python -m abiforge.run.compiler_packing /tmp/packing-full.json
python -m abiforge.run.compiler_packing /tmp/packing-compact.json --reference /tmp/packing-full.json
python -m abiforge.run.compiler_packing /tmp/packing-artifacts.json --reference /tmp/packing-full.json --artifacts
```

### GCC enum and wide-character widths

The 1,876-profile GCC 14.2.0 reference covers C11, C23, C++17 and C++20. It
replays every ordered pair of the positive and negative enum
and wchar width switches, including repeated switches. The
warning profiles exercise each named enable, disable, promote
and demote selector in its applicable languages, its order
relative to warning groups, and selected cross-language and
representation interactions.

The fixture brackets the unsigned 8- and 16-bit boundaries and
the signed 8-bit boundary. Short enums use smaller underlying
types where the enumerators fit. The fixed `unsigned int` enum
keeps its width in C23 and C++. Short wchar changes the size
and signedness of the wide-character type. The two switches
independently affect the packet layout and together move its
wide-character field from byte 8 to byte 2.

The object and shared library supply exact ELF bytes, DWARF
enum widths and encodings, and packet size and offsets. A frozen
client calls through scalar signatures and records the compiled
layout, a byte selected at the wide-character offset, and
whether casting 0x12345 to wchar retains the high bit.
The provider is compared to its default-width baseline with
AbiCheck. A separate compile-only probe records enum comparisons,
conversions, language-specific defaults and declaration
conflicts. The C enum/integer mismatch becomes a hard error
under short enums even if its warning is disabled. The retired
`-fenum-int-equiv` spelling emits a driver warning and leaves
the measured artifacts unchanged.

All profiles produce a provider, and 677 reject the compile-only
probe. The minimum schedule for diagnostics, exact ELF and
outcomes has 285 profiles. The minimum schedule for compilation
outcomes, exact ELF and results has 52. Each schedule rebuilds
one representative per distinct reference observation.

```sh
python -m abiforge.run.compiler_enum_widths /tmp/enum-widths-full.json
python -m abiforge.run.compiler_enum_widths /tmp/enum-widths-compact.json --reference /tmp/enum-widths-full.json
python -m abiforge.run.compiler_enum_widths /tmp/enum-widths-artifacts.json --reference /tmp/enum-widths-full.json --artifacts
```

### Linux L2 with Clang packing and width options

The Clang 19.1.1 campaign covers C11 and C++17 on Linux x86-64 SysV LP64.
The `-O2` reference includes the defaults, every ordered pair of declared
packing and width options with repeats, every order of the bare, negative
and valued packing forms, and every order of a valid packing form with
both enum and wchar width switches. It also checks selected warning
promotion and suppression combinations. The `-O0` profiles replay
defaults, individual options and the two width switches at packing cap 2.

Numeric packing takes priority over bare packing switches in both orders.
Clang warns about the unused switches. The warning can cause a build
refusal under `-Werror`. Nested packing pragmas override the default cap,
and the final pop restores it. The fixture includes cap 3 and two invalid
integral spellings. The declared enum range and the SysV data model bound
the width and layout conclusions.

Each accepted profile supplies exact object and library fingerprints,
DWARF field offsets, LLVM argument and return signatures, and frozen
client output. The client reads the same bytes through stable scalar
entry points, including the byte at the provider's wide-character field
offset. The Clang header frontend extracts the stripped provider twice.
With the provider's flags, L2 detects layouts and call conventions that
changed. With the default flags and identical headers, it reports no
change for these fixtures. The separate native observations show the
breaks in the latter case.

The two compact schedules independently compile one representative per
distinct observation in the complete reference. The full observation
includes compiler diagnostics. The artifact projection includes compile
exit, exact binaries, DWARF, client and LLVM observations, and both L2
results. Distinct observations give the lower bound for each schedule.
The reference contains 1,320 profiles with 1,144 providers and 176
expected refusals. The minimum schedules contain 130 profiles with
diagnostics and 71 profiles without diagnostic text.

The pre-build schedule selects one profile for each of 71 modeled artifact
keys. Successful builds retain the C11 or C++17 dialect, optimization,
effective packing cap, enum width and wchar width. For this fixture,
caps above 16 share the cap-16 key. Refusals share one key because the
artifact projection records the exit code and absence of a provider.
[Lean](../formal/lean/AbiLean/ClangLayoutOptions.lean) proves the lower bound
when native observations distinguish these keys. The exhaustive test checks
that each of the 1,320 profiles agrees with its rebuilt representative and
that all 71 representatives give distinct artifact observations. Use the
full schedule to validate the model when the compiler or fixture changes.

For exact diagnostic text, the pre-build model retains the ordered unused
packing switches, warning promotion and the invalid numeric spelling.
A promoted unused-switch error stops the driver before numeric validation.
It gives 70 successful configurations without diagnostics, 48 successful
configurations with warnings and 12 refusals. Lean constructs a representative
for each of the 130 keys and proves minimality when the reference observations
agree within each key and distinguish the keys. The
[exported schedule](../formal/fixtures/clang_layout_diagnostics.tsv) lists
the driver arguments and the key for each representative. The runner picks
the first declared profile in each of the same classes. Use this schedule
for the validated Clang 19.1.7 environment. Revalidate with a complete
reference when the driver or diagnostic environment changes.

```sh
python -m abiforge.run.clang_layout_options /tmp/clang-layout-diagnostics.json --cc clang-19 --predicted-diagnostics
python -m abiforge.run.clang_layout_options /tmp/clang-layout-predicted.json --cc clang-19 --predicted-artifacts
python -m abiforge.run.clang_layout_options /tmp/clang-layout-full.json --cc clang-19
python -m abiforge.run.clang_layout_options /tmp/clang-layout-compact.json --reference /tmp/clang-layout-full.json
python -m abiforge.run.clang_layout_options /tmp/clang-layout-artifacts.json --reference /tmp/clang-layout-full.json --artifacts
```

### x86-64 PIC and PIE

The reference checks the default, six single selectors, and all ordered
pairs of distinct selectors from `-fpic`, `-fPIC`, `-fpie`, `-fPIE`,
`-fno-pic` and `-fno-pie`. It links those 37 object profiles with all
16 ordered subsets of `-shared`, `-pie` and `-no-pie`. The 592-profile
matrix uses native x86-64 GCC configured to default to PIE.

GCC's last selector wins at each stage. The runner verifies both
preprocessor macros and the relocation to a preemptible data symbol
in each relocatable ELF. PIC emits a GOT relocation in this fixture.
The shared link rejects the direct PC-relative alternative, which
links successfully into a PIE or a non-PIE executable. Each accepted
output is checked for its ELF type, dynamic interpreter and PIE flag.

The reference produces 467 output ELFs and 125 link rejections. For the
60 shared providers, a frozen client reads the provider's own value and
a second reads the executable's overriding value. The checker reports
the same shared ABI across those builds. The independently rebuilt
15-profile compact schedule preserves every joint observation.

```sh
python -m abiforge.run.compiler_pic_pie /tmp/pic-pie-full.json
python -m abiforge.run.compiler_pic_pie /tmp/pic-pie-compact.json --compact
```

### x86-64 PLT calls and binding policy

The 325-profile reference crosses five ordered subsets of `-fplt` and
`-fno-plt` with 65 ordered subsets of four linker argument forms.
The forms pass `-z now` and `-z lazy` through either `-Wl` or
`-Xlinker`. Each forwarding form appears at most once per command.
The last selector at each stage governs its own result.

The compiler changes the external function's object relocation between
`R_X86_64_PLT32` and `R_X86_64_GOTPCRELX`. GNU ld then emits
`R_X86_64_JUMP_SLOT` or `R_X86_64_GLOB_DAT`, respectively. Its binding
selector controls the ELF bind-now tags in both cases. The runner also
records the dependency's identity and the GNU RELRO segment. The
dependency is present when the frozen client runs.

All 325 linked libraries run the original client successfully. With
`-z relro` fixed, the checker reports `RELRO_WEAKENED` when comparing
an eager-binding baseline to a lazy-binding replacement. A separate
lazy-binding baseline produces no findings against either mode.
Four independently rebuilt profiles preserve the object, ELF, client
and checker observations of the full matrix.

```sh
python -m abiforge.run.compiler_plt_binding /tmp/plt-binding-full.json
python -m abiforge.run.compiler_plt_binding /tmp/plt-binding-compact.json --compact
```

### C and C++ global data storage

The reference crosses four ordered selections of `-x c` and `-x c++`
(each alone and both orders) with five sequences each for
`-fcommon` / `-fno-common` and
`-fzero-initialized-in-bss` / `-fno-zero-initialized-in-bss`.
Each switch pair includes the default, each switch alone and both orders.
The compiler's predefined macros identify the selected language independently
of the object files.

Each of the 100 command profiles links a primary tentative definition against
three second translation units. The second definition is tentative, explicitly
zero-initialized or initialized to 41. GCC produced 60 successful links for
C with `-fcommon` in effect and 240 duplicate-definition rejections for the
other profiles. The runner verifies exact object and provider hashes and
reads symbol sections and widths directly from ELF. In the successful cases,
a tentative symbol begins in `SHN_COMMON` and the final definition lands in
`.bss` or `.data`. The zero-placement switch moves explicit zero initializers
between `SHT_NOBITS` and `SHT_PROGBITS`. The initialized control stays in
`.data`.

The frozen client reads all three exported objects and checks the same total
through the library's function. The reference validates the binary-only
checker's attributed alignment findings against the linked symbol addresses.
Some placements lower the inferred address alignment even though every
observed symbol keeps its declared `int` width. In a CLI control for the
tentative merge, the symbols-only report records an inferred alignment of 8
→ 4 and gives `UNCONFIRMED`. Supplying the shared public header gives
`NO_CHANGE`. Six independent profiles
preserve the full observations, including each link outcome, client exit and
checker finding.

```sh
python -m abiforge.run.compiler_data_storage /tmp/data-storage-full.json
python -m abiforge.run.compiler_data_storage /tmp/data-storage-compact.json --compact
```

### Function and data sections with linker garbage collection

The reference crosses the default, the positive and negative forms, and both
orders of three switch pairs. GCC compiles with `-ffunction-sections` and
`-fdata-sections`, and `-Wl` forwards `--gc-sections` and `--no-gc-sections`
to GNU ld. Thirteen explicit-root sequences cover no root, either private
symbol alone, and both symbols in both orders. The runner uses `-Wl` and
`-Xlinker` to forward `--undefined` for each symbol.

The fixture has a public function, a live private function and object, and
an unreferenced private function and object. The runner inspects the object
symbol table and validates GNU ld's removal trace against the final symbol
table. An unrooted symbol is discarded when garbage collection is enabled
and its own input section separates it from the live code or data. Every
linked library exports the same function and the frozen client returns 17.
The binary-only AbiForge checker reports `NO_CHANGE` in all cases.

Of the 1,625 profiles, 1,513 keep both private symbols, 52 discard only the
function, 52 discard only the object, and eight discard both. Four exact
linked ELF images cover these outcomes. Preserving the per-symbol object
section as well requires nine independently rebuilt profiles, which reproduce
the whole reference from the compiler output through the checker.

```sh
python -m abiforge.run.compiler_sections /tmp/sections-full.json
python -m abiforge.run.compiler_sections /tmp/sections-compact.json --compact
```

### Link-time optimization and the GCC linker plugin

The GCC 14.2 reference crosses five compile-time orders each for `-flto` /
`-fno-lto` and `-ffat-lto-objects` / `-fno-fat-lto-objects`, including the
default, each switch alone and both orders. The same five-order domain
applies to `-fuse-linker-plugin` / `-fno-use-linker-plugin` at link time.
The link LTO domain contains the default, the four single selectors
`-flto`, `-fno-lto`, `-flto=1` and `-flto=2`, and all twelve ordered pairs
of distinct selectors.

The runner reads the native text, LTO sections and embedded fat-object
options of both input objects. At link time it observes the `collect2`
plugin argument, the `lto-wrapper` resolution file, and the requested
whole-program-analysis and local transformation passes. With
`-fno-lto -flto=2`, GCC keeps LTO disabled. With `-fno-lto -flto`, the plain
enable reactivates it. Without the plugin, slim objects fail the required
export check. Fat objects still permit optimization through `collect2`
when LTO is enabled.

The full 2,125-profile run produces 1,395 native providers, 330 providers
optimized through the plugin, 88 optimized through `collect2`, and 312
expected thin-object link rejections. The accepted runs produce three
exact ELF images. The optimized images omit the hidden helper symbol,
and all accepted replacements preserve the frozen client's exit of 44 and
the binary-only AbiForge checker's `NO_CHANGE` result. Thirteen independently
rebuilt representatives preserve the exact object bytes, link routing,
diagnostics, providers, client results and checker results. The numeric
option evidence covers link requests of one and two workers in this fixture.

```sh
python -m abiforge.run.compiler_lto /tmp/lto-full.json
python -m abiforge.run.compiler_lto /tmp/lto-compact.json --compact
```

### LTO compression and partitioning

The GCC 14.2 reference crosses the default and all 20 advertised
`-flto-compression-level=` values with 26 link orders. The orders cover
the default, each of `1to1`, `balanced`, `max`, `none` and `one`, and
both orders of each distinct pair. GCC rejects levels `-1` and `20`.
It also rejects an unknown partition mode on its own and on either side
of a valid mode.

For each of the fixture's three translation units, the runner reads the
compression option saved in the object, hashes the stored sections and
decodes the Zstandard frames. All levels preserve the decoded LTO sections.
The recorded compression options make each level a distinct exact object
input, including the default. The campaign requires the `zstd` CLI and
a GCC build that emits Zstandard LTO sections.

The compiler trace confirms the partition arguments passed to `lto1` and
the resulting number of transformation invocations. When `none` occurs
anywhere in an order, GCC runs one monolithic optimization invocation.
The other profiles run whole-program analysis and one, three or six
transformation invocations in this fixture. All 546 providers preserve
the four expected dynamic exports, the frozen client's exit of 47, and the
AbiForge checker's `NO_CHANGE` result. They produce three exact linked ELF
images.

Eighty-four independently rebuilt profiles preserve the stored LTO objects,
link phases, linked ELF, client and checker. Four independently rebuilt
profiles preserve those link observations and the decoded LTO sections.
Both counts are checked against the entire reference.

```sh
python -m abiforge.run.compiler_lto_parameters /tmp/lto-parameters-full.json
python -m abiforge.run.compiler_lto_parameters /tmp/lto-parameters-compact.json --compact
python -m abiforge.run.compiler_lto_parameters /tmp/lto-parameters-decoded.json --decoded
```

### LTO phase reports and type mismatch diagnostics

The GCC 14.2 reference links a pair of matching translation units and a
pair that disagree about the type of one hidden object. For each input pair
it crosses five orders each of `-flto-report` / `-fno-lto-report`,
`-flto-report-wpa` / `-fno-lto-report-wpa` and
`-flto-odr-type-merging` / `-fno-lto-odr-type-merging`. Each domain includes
the default, both individual switches and both orders. The warning domain
contains the default, each of `-Wlto-type-mismatch`, `-Wno-lto-type-mismatch`,
`-Werror=lto-type-mismatch` and `-Wno-error=lto-type-mismatch`, and all
twelve ordered pairs of distinct switches.

The runner checks the WPA and LTRANS headings, hashes their statistics lines
and validates their reported file counts. A fixed working directory keeps
the serialized LTRANS declaration sizes comparable across runs. The full
report includes WPA and LTRANS on an accepted link. A promoted type mismatch stops before LTRANS.
GCC attributes the diagnostic to the hidden symbol and names both types.
A specific error request enables the warning if it follows explicit
suppression. Suppression following the error request silences the warning.
GCC identifies the ODR-type-merging switch as ignored in its option help for
all five orders. Those orders preserve the measured reports and link results.

The 4,250 cases yield 2,750 quiet links, 875 warning links and 625
promoted errors. Every accepted link preserves the two public exports and
the frozen client's exit of 44. The client calls only the independent probe.
The binary-only AbiForge checker reports `NO_CHANGE` on all accepted replacements.
Eleven independently rebuilt profiles preserve the exact linked ELF,
diagnostics, report statistics, client and checker outcomes.

```sh
python -m abiforge.run.compiler_lto_diagnostics /tmp/lto-diagnostics-full.json
python -m abiforge.run.compiler_lto_diagnostics /tmp/lto-diagnostics-compact.json --compact
```

### x86-64 TLS models and late loading

The GCC reference crosses the default and all single and ordered-pair
selections for four `-ftls-model=` values, two `-mtls-dialect=` values
and the two forms of `-mtls-direct-seg-refs`. Each of the 425 profiles
builds one threaded fixture and a second fixture with a 32 KiB TLS
segment. The runner reads TLS relocations from ELF, including descriptor
relocations for the module, and inspects FS addressing in the late-load
object.

The direct executable link succeeds for every profile. The frozen client
checks addresses and initialized and updated values across three threads.
For each fixture, 325 profiles produce a shared library and 100 local-exec
profiles encounter the linker rejection for `R_X86_64_TPOFF32`. The frozen
client also succeeds for the 325 libraries loaded at startup. The late
glibc loader admits the 225 dynamic-model profiles and rejects the 100
initial-exec profiles because the static TLS block cannot accommodate the
fixture. AbiForge verifies the `DF_STATIC_TLS` change and the loader result
on the same ELF. The GNU2 profiles also exercise the removal of the
`__tls_get_addr` import and its dependency.

Ten independently rebuilt profiles reproduce the complete joint
observation, including both objects, the direct executable, both ELF
libraries or linker rejections, the client outcomes and the checker
findings.

```sh
python -m abiforge.run.compiler_tls /tmp/tls-full.json
python -m abiforge.run.compiler_tls /tmp/tls-compact.json --compact
```

### C++ vector arguments, results and AVX target options

The Clang SysV fixture uses two public 32-byte-aligned wrappers around the
same eight-lane float vector. AVX changes the trivial wrapper's argument
from stack memory to YMM transport and its result from a hidden result
pointer to a vector register. A user-defined destructor on the second
wrapper keeps its argument and result indirect. A reference result still
returns an address. The headers and exported names stay the same across
the old library and its replacements.

L2 with the default parse context reports no change. With the target options
attached to each operand, L2 reports the direction of both changes for the
trivial wrapper. Transitions between AVX and AVX2 have no transport changes.
An independent LLVM IR check verifies the parameter and result signatures.
On an AVX2 host, the frozen client exercises the indirect paths with every
replacement. It uses the trivial wrapper only when the two lowerings agree.

[Lean](../formal/lean/AbiLean/SysvCxxWideVector.lean) enumerates nine
transitions and proves a minimum of four for the joint endpoint transport
classes, diagnostics and replay observations. The measured functions have
C linkage and an ELF export. The argument witness has an `int` result and
a final fixed argument, optionally preceded by scalar `double` arguments.
Seven doubles leave YMM7 available with AVX. Eight use every SSE argument
slot, so the vector stays on the stack under all three configurations.
Compiler IR and assembler independently witness the boundary. Both the
indirect call and the exhausted-bank call run with every replacement.
The mixed-bank fixture adds five or six `unsigned long` arguments, seven
`double` arguments and a trivial 16-byte aggregate with one field of each
type. With five integers the aggregate consumes the last GPR and the last
SSE slot, so the following vector stays on the stack. With six integers
the aggregate goes wholly to the stack and leaves YMM7 available with AVX.
L2 reports the register/stack change for the trailing vector only in the
second case. The safe native control always calls the first case and calls
the second case only when the endpoint transports match.

The return witness has no arguments. Both use a fully aligned wrapper
with one vector field and known trivial-for-calls semantics.
The local AVX fixture below covers a single argument without register pressure.

```sh
python -m abiforge.run.sysv_cxx_wide_vector /tmp/cxx-wide-vector /tmp/cxx-wide-vector.json --compact
```

### C++ vector arguments after same-size prefix changes

The same-target matrix builds each pair with identical flags. Both prefix
records have 16-byte size and alignment. One contains a `double` and
tail padding. The other adds an `unsigned long` in that padding. Six
integer arguments and seven doubles precede the prefix. The padded prefix
takes XMM7, so the following vector goes to the stack. The mixed prefix
goes to the stack because the integer bank is full, leaving YMM7 available
for the vector with AVX enabled.

Option-aware L2 reports the trailing vector transition on AVX and AVX2.
With AVX disabled, the trailing vector stays on the stack and L2 reports
the prefix transition instead. The fixture checks the compiler's IR and
machine code for both parameters. The frozen executable checks a stable
entry point on every pair and calls the changed signature only when the
prefixes agree.

[Lean](../formal/lean/AbiLean/SysvCxxVectorPrefix.lean) enumerates twelve
same-target transitions and proves that seven preserve the observed
placements, L2 diagnostic selection and compatible execution results.

```sh
python -m abiforge.run.sysv_cxx_vector_prefix /tmp/cxx-vector-prefix /tmp/cxx-vector-prefix.json --compact
```

### C++ vector arguments after a destructor changes call triviality

A second same-target matrix retains the prefix's size, alignment and
data-member offset. Adding a user-provided destructor changes how the prefix
is passed. The trivial form arrives in XMM7. The non-trivial form arrives
through an invisible pointer on the stack because six integer argument
registers are already in use. This leaves YMM7 for the following vector
with AVX enabled. Without AVX, the vector remains on the stack in both forms.

L2 reports the call-triviality change for the prefix in either regime and
adds a separate trailing transport finding under AVX. LLVM IR and machine
code witness the two placements. The unchanged-client control executes the
declared call when the two prefix forms match. On changes it executes the
stable control entry point and inspects the incompatible call separately
through compiler output.

The [Lean matrix](../formal/lean/AbiLean/SysvCxxVectorPrefix.lean) retains
seven of twelve same-target transitions for this variant.

```sh
python -m abiforge.run.sysv_cxx_vector_prefix /tmp/cxx-vector-destructor /tmp/cxx-vector-destructor.json --compact --destructor
```

### C++ vector arguments after a hidden result pointer consumes a register

The fixture returns an eight-byte C++ wrapper with the same field, size and
alignment under both headers. With a trivial result, the value returns in
RAX. Five explicit integer arguments leave one integer slot available and
seven doubles leave one SSE slot available. The mixed INTEGER/SSE argument
takes both slots, so the trailing vector is passed on the stack.

A user-provided destructor makes the result indirect. The hidden result
pointer uses RDI. After the explicit integer arguments, the mixed aggregate
has no integer slot and goes wholly to the stack. This leaves YMM7 for the
last vector with AVX. Without AVX the vector remains on the stack. L2
reports the result change and the change to the mixed argument or the
trailing vector, according to the selected target. The compiler IR and
assembler check the actual transports independently. Frozen clients execute
the matching call and use the stable control export on incompatible pairs.

[Lean](../formal/lean/AbiLean/SysvCxxVectorSret.lean) enumerates twelve
same-target transitions and proves a minimum of seven for the joint result,
argument, diagnostic and replay observations.

```sh
python -m abiforge.run.sysv_cxx_vector_sret /tmp/cxx-sret-rollback /tmp/cxx-sret-rollback.json --compact
```

### C++ vector arguments and returns with local AVX settings

This matrix covers directly exported Clang C++ functions with file-scope
`extern "C"` linkage. The return function takes no arguments. The argument
functions take zero, six, seven or eight fixed scalar `double` arguments,
followed by a trivial 32-byte aligned wrapper around eight floats, and
return `int`.

With AVX disabled for the translation unit, Clang uses a hidden return
pointer and an aligned stack argument under both local target settings.
With AVX enabled for the translation unit, the local target controls the
machine placement of a direct vector. With no scalar prefix or with six
doubles, local `no-avx` takes two XMM registers and local `avx` takes one
YMM register. With seven doubles, local `no-avx` puts the low half in XMM7
and the high half on the stack, while local `avx` uses YMM7. With eight
doubles, both targets use aligned byval memory.

The mixed-prefix cases add five or six `unsigned long` arguments before
seven doubles, then place a trivial `{ unsigned long, double }` record
before the vector. With five integers, the record occupies the last GPR
and XMM slot, so both targets pass the vector in aligned byval memory.
With six integers, the entire record rolls back to memory. The vector
uses YMM7 with local AVX. With local AVX disabled, the low half uses XMM7
and the high half follows the mixed record on the stack.

One variant keeps the five-integer signature and returns a non-trivial
eight-byte wrapper. The hidden result pointer occupies RDI, so the mixed
record rolls back to memory and frees XMM7. The vector then changes from
XMM7 plus the stack to YMM7 as local AVX is enabled. The witness checks
the hidden pointer in IR and assembly. The frozen C++ client reads the
returned value on compatible pairs.

The two-vector variants use zero, six, seven or eight doubles. With
six doubles and local `no-avx`, the first vector occupies XMM6 and XMM7.
The second is direct in LLVM IR but both halves go to the stack. With
local AVX the vectors occupy YMM6 and YMM7. With seven doubles, the second
vector has an aligned stack slot under both target settings. Its slot
moves by 32 bytes when local AVX is disabled and the first vector uses
XMM7 plus the stack. L2 identifies the first changed explicit parameter
in each function. With eight doubles, both vectors remain in their
aligned stack slots and the frozen client executes the call in every pair.

The compiler IR and assembly confirm these placements. L2 reports exact
directional diagnostics. The frozen client always checks a stable scalar
export, the eight-double call and the five-integer mixed-prefix call.
It runs the other calls when their carriers match. [Lean](../formal/lean/AbiLean/SysvCxxVectorTargetReturn.lean)
proves that five of the twelve transitions suffice for these joint observations.

```sh
python -m abiforge.run.sysv_cxx_vector_target_return /tmp/cxx-local-avx /tmp/cxx-local-avx.json --compact
```

### Clang C++ 512-bit wrapper arguments and returns

A trivial 64-byte aligned wrapper contains one sixteen-lane float vector.
The argument witnesses take zero through eight scalar `double` arguments
followed by the wrapper, and return `int`. The return witness takes no
arguments and returns the wrapper by value.

With a base or AVX-only translation unit, Clang lowers the argument to
aligned stack memory and the return to a hidden pointer. With AVX-512F
enabled in the translation unit, the return and any argument with a free
vector slot are direct vectors in LLVM IR.
The local target selects four XMM registers, two YMM registers or one ZMM
register in machine code. The L2 check uses the translation-unit and local
target settings. On AVX-512F hosts the frozen client exercises matching
placements and calls a stable scalar export for every incompatible pair.

[Lean](../formal/lean/AbiLean/SysvCxxVector512.lean) proves that thirty-six
of eighty-one directed transitions preserve the placements, diagnostics
and replay outcomes. The old and new builds can independently use base,
AVX-only or AVX-512F translation-unit options and any of the three local
targets. The integration test checks all eighty-one with Clang. The matrix
also includes an argument and return without a local target attribute,
so translation-unit flag changes are checked without relying on local
target metadata. Five, six or seven scalar doubles leave room for three, two
or one XMM pieces respectively, with the rest on the stack. With seven
doubles and local AVX, the first half occupies YMM7 and the second goes
to the stack. With local AVX-512F, the vector fits in ZMM7. After eight
doubles all three local settings pass the wrapper in aligned stack
memory. The frozen client executes this control in every pair.

The mixed-prefix witnesses put five or six `unsigned long` arguments
before seven doubles and a trivial `{ unsigned long, double }` record.
With five integers, the record takes the last GPR and XMM slot. The
wrapper stays in aligned byval memory under every local target. With six
integers the record goes wholly to memory, leaving the last vector slot
free. The wrapper then uses XMM7 plus 48 bytes on the stack, YMM7 plus
32 bytes on the stack, or ZMM7 alone. The compiler witness checks both
the mixed record's lowering and the vector pieces' machine placements.
The frozen client calls the five-integer control in every pair.

Two more witnesses return a non-trivial eight-byte C++ wrapper. Its hidden
result pointer takes RDI. With four explicit integers, the mixed record
still takes the final GPR and SSE slot and the vector remains on the
stack. With five explicit integers, the record rolls back to memory.
The vector then uses XMM7 with three spilled pieces, YMM7 with one
spilled half, or ZMM7 alone. The witness checks the hidden pointer in LLVM
IR and the machine store through RDI. The frozen client reads the
returned value when the endpoint placements match, and also runs the
four-integer control on every pair.

The two-vector witnesses take zero, four, six, seven or eight doubles
before the wrappers. After four doubles, disabling AVX locally sends
the second direct vector entirely to the stack. With local AVX, both
vectors fit in YMM4–YMM7. With six doubles only local AVX-512F fits both
vectors in registers. With seven doubles the second vector already has
an aligned byval slot in IR. The slot moves by 64 bytes when a narrower
local target spills part of the first vector before it. L2 reports the
first changed explicit parameter. After eight doubles the frozen
client calls the stable two-vector stack signature in every pair.

The mixed-width cases place 256- and 512-bit wrappers in both orders,
after zero, six, seven or eight doubles. The translation unit can make
one wrapper direct in IR and pass the other through aligned memory.
After six doubles, a 256-bit wrapper can keep its XMM registers while the
following 512-bit wrapper moves from an aligned byval slot to split
stack slots. The checker distinguishes these forms and reports the
second parameter in that case. Both eight-double mixed-width calls
remain compatible and are exercised by the frozen client in every pair.

```sh
python -m abiforge.run.sysv_cxx_vector512 /tmp/cxx-vector512 /tmp/cxx-vector512.json --compact
```

### External C++ TLS initialization

The reference crosses a constant-initialized and a dynamically initialized
provider with five orders of `-fextern-tls-init` and
`-fno-extern-tls-init` on each build side. The 50 profiles check the
default, each switch, and both orders for the provider and the client.
Each client is linked once against the dynamic provider and executed
against the replacement.

ELF inspection shows the TLS symbol moving from `.tdata` to `.tbss`.
The checker attributes the added initialization function. The frozen client with the default
switch imports `_ZTH7cpp_tls` weakly and reads 83 before calling the
provider's function. With `-fno-extern-tls-init` effective on the client,
the import is absent and the first read of dynamic TLS in this fixture is
zero. The subsequent provider call sees 83. The constant-initialized
replacement gives 83 on the first read under either client setting.
The binary checker identifies the removed initialization export in the
dynamic-to-constant direction, while the frozen client's weak import
allows that replacement to execute in this fixture.

Four independently rebuilt profiles reproduce the exact providers,
client objects and executables, weak imports, client outcomes and
directional checker findings.

```sh
python -m abiforge.run.compiler_tls_init /tmp/tls-init-full.json
python -m abiforge.run.compiler_tls_init /tmp/tls-init-compact.json --compact
```

### C++ allocation and deallocation overloads

The GCC reference crosses C++11, C++14 and C++17 with 37 aligned-allocation
orders and five sized-deallocation orders. The aligned orders include the
default, each single switch and all ordered pairs of distinct selectors
from `-faligned-new`, `-fno-aligned-new` and `-faligned-new=` values 16, 32,
64 and 128. The sized orders cover the default, both forms of
`-fsized-deallocation` and both orders. The compiler's predefined macros
verify the selected language, default new alignment and feature availability.

The provider creates and destroys a 64-byte-aligned object. The frozen
client exports the two allocation overloads and four deallocation
overloads, checks address alignment and object value, and records the
actual calls and arguments. Its ordinary allocation guarantees 128-byte
alignment, covering the largest selected threshold. The runner checks the
provider's exact versioned operator imports and independently reads
`.gnu.version_r`. The aligned paths require `CXXABI_1.3.11`. The ordinary
sized path requires `CXXABI_1.3.9` as well as `GLIBCXX_3.4`.

All 555 profiles complete the replacement client check. The four call
routes produce four exact ELF images. The checker compares each with an
ordinary unsized baseline and an aligned sized baseline. It attributes
changes to the relevant imported overloads and version nodes. A switch
to the aligned path from the ordinary baseline raises
`COMPATIBLE_WITH_RISK`.

Thirty independently rebuilt profiles preserve both the compiler macros
and the ABI observation. Four independently rebuilt profiles preserve the
exact ELF, imports, version needs, frozen client and checker observations.
Both schedules are compared with the complete reference.

```sh
python -m abiforge.run.compiler_allocation /tmp/allocation-full.json
python -m abiforge.run.compiler_allocation /tmp/allocation-compact.json --compact
python -m abiforge.run.compiler_allocation /tmp/allocation-abi.json --abi
```

### C++ allocation warnings and promotion

The aligned-new grid crosses three allocation settings with 122 warning
orders. Those orders cover the default, eleven single selectors and each
ordered pair of distinct selectors. They include the bare and negative
`-Waligned-new` forms, the `none`, `global` and `all` levels, and global and
option-specific warning promotion. The fixture allocates one over-aligned
type through global new and another through a class-specific allocator.
The `all` level reaches the class-specific site. GCC accepts the specific
promotion spelling `-Werror=aligned-new=all` and rejects the bare
`-Werror=aligned-new` and an empty level.

The sized-deallocation grid crosses four sets of provider delete
definitions, five enablement orders and 37 warning orders. It covers a
provider defining neither overload, only either overload, or both, and
checks which missing signature GCC reports. The fixture links with
`-Bsymbolic-functions` so its own delete definitions provide a measurable
alternative to the frozen client's interposed operators. The client checks
ordinary, aligned and provider-local routes as applicable.

The reference contains 366 aligned-new and 740 sized-deallocation builds.
There are 830 quiet builds, 110 warning builds and 166 rejected builds
with no provider object. Each accepted build preserves the ELF bytes and
checker verdict of a warning-free control with the same code settings.
Thirty independently rebuilt profiles preserve the complete diagnostic
text and all build, client and checker observations. Nineteen preserve
diagnostic subjects and severity together with those build, client and
checker observations. The exact schedule also preserves the alignment
hint and GCC's promotion trailer.

```sh
python -m abiforge.run.compiler_allocation_diagnostics /tmp/allocation-warnings-full.json
python -m abiforge.run.compiler_allocation_diagnostics /tmp/allocation-warnings-compact.json --compact
python -m abiforge.run.compiler_allocation_diagnostics /tmp/allocation-warnings-summary.json --summary
```

### C++ static lifetime and exception handling

The GCC reference crosses five orders each for `-fthreadsafe-statics`,
`-fuse-cxa-atexit` and `-fuse-cxa-get-exception-ptr` with two source
visibility settings for the destructor's class. Each flag domain contains
the default, both forms and both orders. The 250 profiles compare the
object imports with the linked library's versioned imports and exports.

A frozen client initializes a local static. Its first attempt throws and
its second succeeds. The client verifies that the destructor runs once
when the library unloads. It also catches a derived exception by
value through its secondary base. With `-fuse-cxa-get-exception-ptr` in
effect the copy observes one uncaught exception. With the disabling form
the copy observes zero. The object registration call switches between
`__cxa_atexit` and `atexit`. The linked fixture imports `__cxa_atexit` under
both settings.

A second frozen client requires both exported destructor aliases and
checks their addresses at startup. It starts in 75 profiles. The loader
rejects it in 175, where the replacement has hidden or removed the
aliases. AbiForge checks the guard imports, the exception pointer import
and its `CXXABI_1.3.1` requirement, and the destructor exports against
separate public and hidden baselines. Twelve independently rebuilt
profiles reproduce the exact artifacts, both clients and attributed ABI
findings. Public and hidden source settings share a representative when
the compiler emits byte-identical artifacts with `-fno-use-cxa-atexit`.

```sh
python -m abiforge.run.compiler_lifetime /tmp/lifetime-full.json
python -m abiforge.run.compiler_lifetime /tmp/lifetime-compact.json --compact
```

### GCC constant merging and data sections

The reference crosses `-O0`, `-O2` and `-Os` with 17 merging orders and
five data-section orders. The merging orders cover the default, each form
of `-fmerge-constants` and `-fmerge-all-constants`, and both orders of
each distinct pair. The data-section orders cover the default, both forms
of `-fdata-sections`, and both orders. Each of the 255 profiles compiles
two translation units independently.

The runner checks section flags and entry sizes for the string literals
and named constant arrays. It also checks their contents and counts
distinct addresses in the linked ELF. The frozen client compares addresses
returned by the five exported accessors and verifies the contents, with
a distinct array as a control. It observes separate addresses in 125
profiles, shared literal addresses in 94, and shared literal and named
array addresses in 36. `-fdata-sections` keeps the named arrays separate
with `-fmerge-all-constants` in this fixture.

Both ABI-checker baselines yield `NO_CHANGE` for every profile. The
independent address check captures the runtime identity difference.
Fifteen independently rebuilt profiles reproduce the exact object
sections and the complete linked observation. Nine independently rebuilt
profiles reproduce the linked ELF, frozen client and checker results.

```sh
python -m abiforge.run.compiler_merge_constants /tmp/merge-full.json
python -m abiforge.run.compiler_merge_constants /tmp/merge-compact.json --compact
python -m abiforge.run.compiler_merge_constants /tmp/merge-linked.json --linked
```

### GCC DWARF type units and debug strings

The reference crosses DWARF 4 and 5 with three ordered option families.
Each of `-fdebug-types-section`, `-fmerge-debug-strings`, and
`-grecord-gcc-switches` is tested at its default, in both explicit forms,
and in both orders of the pair. The 250 profiles each build an original
provider and a replacement with two equal-sized public members reordered.
A client built against the original declaration reads distinct values from
the members through two exported accessors.

The runner queries GCC for the effective settings, reads ELF section flags
and sizes, and uses GNU `readelf` to
check that DWARF 4 type units reside in `.debug_types` and DWARF 5 type units
are encoded as `DW_UT_type` in `.debug_info`. It checks type signatures,
member offsets, and the flag spellings recorded in `DW_AT_producer`.
Each frozen client run confirms the original or swapped offset behavior.

For two providers built with the same profile, the DWARF-only checker
reports both changed offsets in all 250 profiles, with and without type
units. The unchanged provider compared across type-unit settings yields no
finding.
The receipt preserves these findings alongside the frozen client results.

Twenty-six independently rebuilt profiles preserve the original and swapped
objects and linked ELF bytes, compiler settings, producer strings, client
results, and checker
findings. Eight independently rebuilt profiles preserve DWARF versions,
string section flags, type-unit storage and signatures, member offsets,
client results, and checker findings. Both schedules are compared against
the complete reference domain.

```sh
python -m abiforge.run.compiler_dwarf_type_units /tmp/dwarf-full.json
python -m abiforge.run.compiler_dwarf_type_units /tmp/dwarf-compact.json --compact
python -m abiforge.run.compiler_dwarf_type_units /tmp/dwarf-layout.json --layout
```

### GCC split DWARF and debug compression

The reference crosses DWARF 4 and 5, five split-DWARF orders, and 37
compression orders. The compression orders cover the default, each single
spelling, and both orders of every distinct pair. The six spellings are
`-gz`, `-gno-z`, and the four values of `-gz=` accepted by GCC 14.2.
Each profile compiles a two-translation-unit provider and a replacement
with two equal-sized fields swapped. The fixed debug level is `-g2`.

GCC's `-###` output records the DWO extraction steps and the compression
arguments forwarded to the assembler and linker. In the GCC 14.2 and
GNU binutils 2.44 run, `-gz=zlib-gnu` is accepted without a corresponding
forwarded argument. Giving both `-gz=zlib` and `-gz=none` forwards zlib
first and then disables compression in either input order.

The runner reads ELF compression headers, checks the linked skeleton IDs
against their named sidecars, and verifies the field offsets from the
full debug information. It runs the frozen client with the original,
replacement, and split replacement without sidecars. GNU readelf verifies
which sidecars can be loaded. abicheck reports the offset changes in all
370 profiles: inline or split, plain or compressed with zlib or Zstandard.
Without the replacement sidecars it reports no type change and states how
many units it could not read. Comparing independently decompressed copies
gives the same result.

Twenty-eight independently rebuilt profiles preserve the compiler routes,
exact objects, linked ELF and sidecars, and client and checker outcomes.
Twelve independently rebuilt profiles preserve those artifacts and outcomes
when the driver routing itself is outside the comparison. Both schedules
are checked against all 370 reference profiles.

```sh
python -m abiforge.run.compiler_split_dwarf /tmp/split-full.json
python -m abiforge.run.compiler_split_dwarf /tmp/split-compact.json --compact
python -m abiforge.run.compiler_split_dwarf /tmp/split-artifacts.json --artifacts
```

### GCC debug levels and DWARF offset widths

The reference covers the default, every single flag, and both orders of
every distinct pair drawn from `-g`, `-g0` through `-g3`, `-gdwarf`, and
`-gdwarf-2` through `-gdwarf-5`. Each of these 101 selector orders is paired
with the default, either explicit width, or both orders of
`-gdwarf32` and `-gdwarf64`. The 505 profiles each build an original ELF
and a replacement that swaps two same-sized fields.

The runner queries GCC for its selected DWARF version and offset width.
GNU readelf checks compilation-unit headers, line information, member
offsets, and a fixture macro at level three. A bare or versioned debug
selector raises a preceding level zero or one to level two, while an
explicit final `-g0` or `-g1` sets that level. An explicit version remains
selected after a bare `-g` or `-gdwarf`.

The frozen client observes the offset swap in every profile. The
in-process checker reports both changed offsets in all 400 profiles at
level two or three. It returns `NO_CHANGE` in 55 profiles without debug
sections and in 50 with line information but no record layout.

The public CLI controls report `UNCONFIRMED` with debug sections absent
and when both libraries have level-one debug information.
With both libraries at level two it reports the reordered layout as
`BREAKING`. Reducing only the replacement to level one while keeping the
layout fixed is `UNCONFIRMED` too, with no apparent type or signature
change.

Thirty-two independently rebuilt profiles preserve the GCC settings,
object and linked ELF bytes, client results, and checker findings.
Twenty-five preserve those artifacts and outcomes when the dormant
compiler settings at level zero are excluded. Both schedules are checked
against the full reference.

```sh
python -m abiforge.run.compiler_debug_levels /tmp/debug-levels-full.json
python -m abiforge.run.compiler_debug_levels /tmp/debug-levels-compact.json --compact
python -m abiforge.run.compiler_debug_levels /tmp/debug-levels-artifacts.json --artifacts
```

### GCC DWARF public indexes and strict mode

The 1,000-profile reference crosses DWARF versions 2 through 5 with ten
ordered public-index selections, five strict-mode orders, and five
DIE-description orders. Each option family covers the default, its
individual spellings, and both orders of every distinct pair. The fixed
debug level is `-g3`.

The runner checks GCC's effective settings, then compares the function
and type index entries to their actual DWARF DIE offsets in each object
and linked library. Standard indexes appear in 300 profiles, GNU indexes
in 300, and the other 400 contain neither index. GNU index entries also
identify the accessor as a global function and the record as a global type.

Strict mode uses `.debug_macinfo` for DWARF 2 through 4 in 300 profiles.
The other 700 use `.debug_macro`. A fixture macro is verified in both
forms. GCC reports that DIE descriptions are enabled in 400 profiles,
and emits the anonymous union member's description in 360. Strict
DWARF 2 suppresses that description in the remaining 40.

In all 1,000 profiles, the frozen client and abicheck confirm both
reordered field offsets. A public CLI control compares the unchanged
provider with standard and GNU indexes and reports `NO_CHANGE`. The
GNU-indexed and strict DWARF 2 replacements with swapped fields both
report `BREAKING`.

Sixty-four independently rebuilt profiles preserve compiler settings,
exact object and linked ELF bytes, and client and checker outcomes.
Thirty-nine preserve those artifacts and outcomes when compiler
settings are outside the comparison. Both schedules are checked against
the complete reference.

```sh
python -m abiforge.run.compiler_dwarf_indexes /tmp/dwarf-indexes-full.json
python -m abiforge.run.compiler_dwarf_indexes /tmp/dwarf-indexes-compact.json --compact
python -m abiforge.run.compiler_dwarf_indexes /tmp/dwarf-indexes-artifacts.json --artifacts
```

### GCC aggregate debug filtering

The 949-profile reference covers `-femit-struct-debug-baseonly`,
`-femit-struct-debug-reduced`, and `-femit-struct-debug-detailed=`.
The single-rule grid crosses definition, direct, indirect, or
unqualified usage with ordinary, generic, or unqualified types and
the four file scopes `none`, `base`, `sys`, and `any`. For every
global rule and scoped rule, it tests both orders within one list and
as two separate flags. It also tests each single rule against both
presets in both orders, plus both preset orders.

The fixed DWARF 5 fixture crosses a companion header, a system header,
and a separate user header with ordinary and template records.
By-value accessors and pointer-returning accessors expose twelve
records to a frozen client. Six more records witness definition-only
emission. The provider enables retention of unused debug types and
links pointer storage from a separately compiled object without DWARF.
The replacement swaps the exposed records' two fields.

GCC accepts 800 profiles and rejects 149 because an indirect rule
allows more than its direct counterpart at the end of a flag. Two
clauses in the same list can repair this intermediate state. The
runner checks the exact diagnostics and confirms the rejected builds
produce no objects. For accepted builds, GNU readelf verifies every
structure DIE and its member offsets or declaration status.

The frozen client observes the swap for all twelve exposed records in
each accepted profile. The checker reports changed offsets for records
whose layouts are emitted. It reports `BREAKING` in 678 profiles and
`NO_CHANGE` in 122 profiles with only forward declarations. For the
all-declaration pair the public CLI reports partial assurance and names the
flag that omitted the members.
The base-only control reports only offsets for the companion-header
records.

Seventeen independently rebuilt profiles preserve the observations of
all 949 reference profiles. The classes are the sixteen observed
ordinary/generic layout pairs and the compiler refusal. The proof
compares exact object and linked ELF hashes, observed DIEs, diagnostic
text, client results, and checker outcomes.

```sh
python -m abiforge.run.compiler_struct_debug /tmp/struct-debug-full.json
python -m abiforge.run.compiler_struct_debug /tmp/struct-debug-compact.json --compact
```

### GCC unused and polymorphic class debug retention

The 500-profile reference crosses `-O0` and `-O2`, DWARF 4 and 5, and
five ordered profiles for each of `-feliminate-unused-debug-types`,
`-feliminate-unused-debug-symbols`, and `-femit-class-debug-always`.
Each option family covers its default, both spellings, and both
orders of the pair.

The provider has an unused record, a dormant variable, and an unused
local function. A frozen client owns a polymorphic class's key
function and vtable. Each provider reads that class through the same
exported accessor. The replacement swaps two same-sized fields.
The runner reads GCC's effective settings, verifies the in-file ELF
symbols and DWARF DIEs, and confirms that only the client defines the
vtable. It distinguishes storage for the dormant variable at `-O0`
from a DWARF constant after its storage is optimized away at `-O2`.

Disabling unused-type elimination retains the unused record's member
offsets. Forcing class debug emission supplies the polymorphic class
layout in the provider. Toggling unused-symbol elimination changes
GCC's query result. The two settings produce identical objects and
linked ELF for each fixed combination of the other measured choices.

The frozen client observes the swap in all profiles. Abicheck detects
both changed offsets in 200 profiles with the class definition and
returns `NO_CHANGE` in 300 profiles with only a declaration. The public
CLI reproduces those two outcomes and marks the second as partial assurance.
Its unchanged-layout control reports no change, with partial assurance, when
the provider loses the full class definition.

Thirty-two independently rebuilt profiles preserve compiler settings,
exact objects and linked ELF, and client and checker outcomes. Sixteen
preserve the artifacts and outcomes when the compiler settings are
outside the comparison. Both schedules are checked against all 500
reference profiles.

```sh
python -m abiforge.run.compiler_debug_retention /tmp/debug-retention-full.json
python -m abiforge.run.compiler_debug_retention /tmp/debug-retention-compact.json --compact
python -m abiforge.run.compiler_debug_retention /tmp/debug-retention-artifacts.json --artifacts
```

### DWARF as the only source

The campaigns above vary one option family over one fixture. The DWARF
catalog (`model/dwarf_catalog.py`) varies the language instead: about 200 C
and C++ constructs, each an edit with the finding it must yield, or a neutral
pair that must yield none. The expected findings follow from the language and
ABI rules, never from a checker or a DWARF dump.

Every construct is one translation unit of one library. A *cell* is that
library built by one producer in one encoding:

- **Producers.** Every installed GCC and Clang, GCC cross compilers for
  AArch64, Arm, RISC-V, POWER and s390x, and MinGW for 32- and 64-bit Windows.
- **Encodings.** DWARF 2 to 5, 64-bit offsets, strict mode, type units, split
  DWARF with and without `.dwp`, dwz and supplementary files, compressed
  sections, LTO, debug links, `-m32`, Clang's simplified template names, DWARF
  inside a DLL, and Mach-O dSYM bundles.

A *lossless* encoding must report every edit, and the old library compared with
the same source in the reference encoding must yield no finding. A *reduced*
encoding (`-g1`, `-gline-tables-only`, `-femit-struct-debug-baseonly`, a lost
`.dwo` or dwz file) must say what it could not describe and must not invent a
removal.

`Construct.silent` lists each fact a producer does not write, with the reason:
DWARF 2 has no namespace entry, DWARF 3 no rvalue reference, DWARF 4 no
`_Atomic` and no alignment. Such a claim is counted as unobservable, never as
passed. A producer or tool the host lacks is reported as unavailable.

```sh
python -m abiforge.run.dwarf_catalog /tmp/dwarf.json --jobs 4
python -m abiforge.run.dwarf_catalog /tmp/cell.json --producer gcc14 --encoding split5 --construct bitfield_width
```

### GCC variable tracking and DWARF location views

The 1,000-profile reference crosses `-O0` and `-O2`, DWARF 4 and 5,
and the ordered policies for variable tracking, assignment tracking,
and location views. For both tracking families it covers the default,
each spelling, and both orders of the pair. The view family adds
`-gvariable-location-views=incompat5` and covers both orders of
every distinct pair among the three spellings.

GCC's option query reports the requested settings. The ELF inspector
checks the structure's field offsets alongside the local-variable
DIEs, location lists, separate or inline view pairs, and entry-view
attributes. DWARF 4 warns and falls back to separate view pairs when
the final view selection is `incompat5`. This occurs in 150 profiles.
DWARF 5 supports the inline representation, which GNU readelf decodes
as view entries inside the location lists. At `-O2`, entry-view
attributes can remain even when GCC emits no variable location list.

Every profile builds an initial provider and a replacement with
two same-sized fields swapped. The frozen client observes the swap
in each profile, and abicheck reports both changed offsets. The
public comparison returns `NO_CHANGE` for an unchanged layout across
the two view encodings and `BREAKING` for the swapped inline-view
pair.

Fifty-eight independently rebuilt profiles preserve the recorded
compiler settings and warnings, exact object and linked ELF bytes,
and client and checker outcomes. Twenty-six preserve the artifacts
and outcomes when settings and warning text are outside the
comparison. Both schedules are checked against the full reference.

```sh
python -m abiforge.run.compiler_location_views /tmp/location-views-full.json
python -m abiforge.run.compiler_location_views /tmp/location-views-compact.json --compact
python -m abiforge.run.compiler_location_views /tmp/location-views-artifacts.json --artifacts
```

### GCC statement frontiers and inline entries

The 1,500-profile reference crosses `-O0` and `-O2`, DWARF 4 and 5,
three location-view settings, and the ordered policies for
`-gstatement-frontiers`, `-ginline-points`, and
`-ginternal-reset-location-views`. Location views use the default or one
of the two explicit settings. Each of the three ordered families
covers the default, both spellings, and both pair orders. All profiles
use debug level `-g2`.

The runner checks requested settings with GCC, then reads ELF line
tables, inline entry attributes, and location-view pairs. In 300
profiles, GCC warns that inline points need statement frontiers.
In 300 profiles it warns that an internal reset needs location views.
The two warnings occur together in 64 profiles. All 1,500 profiles
compile successfully. At `-O2` with views enabled, requesting internal
reset reduces the fixture's location-view pairs from six to three.
The eliminated pairs each had two zero view numbers.

The frozen client observes the field swap and abicheck reports both
changed offsets in every profile. A public comparison of the same
layout across reset settings gives `NO_CHANGE`. With statement
frontiers disabled, the public comparison detects the reordered
layout and returns `BREAKING`.

One hundred thirty-two independently rebuilt profiles preserve
compiler settings, warning text, exact object and linked ELF bytes,
and client and checker outcomes. Twenty-six independently rebuilt
profiles preserve the artifacts and outcomes when compiler settings
and warnings are outside the comparison. Both schedules are checked
against all 1,500 profiles.

```sh
python -m abiforge.run.compiler_line_markers /tmp/line-markers-full.json
python -m abiforge.run.compiler_line_markers /tmp/line-markers-compact.json --compact
python -m abiforge.run.compiler_line_markers /tmp/line-markers-artifacts.json --artifacts
```

### GCC assembler line directives and location views

The 1,000-profile reference crosses `-O0` and `-O2`, DWARF 4 and 5, and
ordered policies for `-gas-loc-support`, `-gas-locview-support`, and
`-gvariable-location-views`. Each family covers its default, each spelling,
and both orders for each pair. The view family includes `incompat5`.

The runner queries GCC, retains its assembly, and checks the `.loc`
directives and symbolic view references. It assembles the retained source
with the same options as the normal source-to-object build. The two paths
produce identical object bytes or matching assembler diagnostics. GNU readelf
checks the line-table version and the location-view encoding in each accepted
object and library. GCC emits assembly for every profile. GNU assembler
rejects 72 profiles with undefined `.LVU` operands. These cases explicitly
request views with optimization enabled, disable assembler line directives,
and leave assembler view support enabled. The DWARF 4 `incompat5` fallback
warns in 150 profiles, including 18 rejected by the assembler.

In the 928 linked profiles the frozen client observes reordered fields and
abicheck reports both changed offsets. When only the line-table producer
changes the public comparison returns `NO_CHANGE`. It returns `BREAKING`
when a provider with compiler-generated line tables changes its layout.

Independently rebuilt sets of 92 profiles preserve the compiler settings,
front-end warnings, exact assembly and ELF, assembler outcomes and diagnostics,
and client and checker results for all 1,000 reference profiles. The projection
that omits the settings and front-end warnings needs 21 profiles. Every
representative in each projection has a distinct observation.

```sh
python -m abiforge.run.compiler_assembler_locations /tmp/assembler-locations-full.json
python -m abiforge.run.compiler_assembler_locations /tmp/assembler-locations-compact.json --compact
python -m abiforge.run.compiler_assembler_locations /tmp/assembler-locations-artifacts.json --artifacts
```

### GCC CTF, BTF and CodeView

The 946-profile GCC 14.2.0 reference covers C17 and C++17 at `-O2` on
Linux x86-64. It selects zero, one, or two distinct switches from
`-gctf`, `-gctf0` through `-gctf3`, `-gbtf`, and `-gcodeview`, in
both orders for pairs. An optional `-gdwarf-4`, `-gdwarf-5`, or `-g0`
occupies every position in each sequence. Separate controls check the
diagnostics for `-gctf4` and `-gbtf0`.

The driver rejects 200 profiles before launching a front end. Selecting
CTF and BTF together names the second format in the diagnostic, even when
the CTF selection uses level zero. The other 746 profiles link and the
frozen client observes the field swap in each. GCC emits CTF and BTF for
the C fixture. The C++ front end issues a CTF note in 268 profiles and
emits neither alternate format for this fixture. CodeView produces no
CodeView ELF sections on this target. In C, `-gctf -g0` leaves DWARF line
metadata and a CTF section without the fixture record. Reversing the order
restores both layout descriptions.

GNU readelf decodes the CTF member offsets, and independent ELF reads
observe the BTF and DWARF layouts. The public AbiCheck comparison
reports `BREAKING` with CTF alone, BTF alone or either format alongside
full DWARF. The line-only control is `UNCONFIRMED`: the client observes the
field swap, and the provider describes no types.
The CTF fixture uses a stable primary filename in GCC's preprocessed
input to support byte comparisons across independent work directories.

The 18-profile schedule preserves driver rejection, front-end selection
and notes, GCC settings, exact object and linked ELF, and client and
checker results. The projection that omits front-end settings and notes
needs 14 profiles. Both sets have distinct observations for every
representative and are independently rebuilt against all 946 reference
profiles.

```sh
python -m abiforge.run.compiler_debug_formats /tmp/debug-formats-full.json
python -m abiforge.run.compiler_debug_formats /tmp/debug-formats-compact.json --compact
python -m abiforge.run.compiler_debug_formats /tmp/debug-formats-artifacts.json --artifacts
```

### GCC debugger levels, toggles and columns

The GCC 14.2.0 reference contains 1,435 C++17 profiles on Linux x86-64.
Its 1,155-cell grid crosses the default DWARF version and explicit versions
4 and 5, the ordinary and GDB debug level selectors, both toggle spellings,
and both column spellings. Toggle cases include both orders and repetitions.
The remaining 280 profiles exercise both orders for different level selectors
when at least one belongs to the GDB family, with default or DWARF 4 output
and with or without the toggle. A separate control checks rejection of
`-ggdb4`.

GCC applies `-gtoggle` once after selecting the level. With no debug level
selected it enables level two, and with a positive level it suppresses debug
emission. The final `-gno-toggle` cancels the request. GNU readelf counts
declaration columns in the DIEs and column changes in the line program.
Turning columns off removes both kinds of column data while preserving
the field offsets at levels two and three.

All profiles run the frozen client on both layouts. AbiCheck reports both
changed field offsets in the 617 profiles with full layout information.
The public CLI reports `UNCONFIRMED` when the toggle removes debug data,
`BREAKING` when it enables layout evidence, and `NO_CHANGE` for the same
layout with different column settings.

Sixteen independently rebuilt profiles preserve GCC's reported settings,
exact ELF, and client and checker outcomes. Thirteen suffice when the
projection omits GCC's settings. Both projections match every reference row.

### GCC retired debug formats and VMS

The 516-profile GCC 14.2.0 reference covers `-gcoff` and levels one
through three, `-gstabs`, `-gstabs+`, `-gxcoff`, `-gxcoff+`, and
`-gvms`. Each selector runs alone and in both orders with ordinary or GDB
levels or explicit DWARF 4 or 5, under the default warning policy, `-w`,
and `-Werror`. The reference also checks every ordered pair of distinct
legacy selectors with and without `-g2`.

The retired formats emit a driver warning under all three warning policies.
Their accepted object and library bytes match those of the effective
debug level. VMS conflicts with an explicit DWARF format in 12 profiles
before the driver launches the front end. In 56 profiles the front end
rejects VMS on this target. A following `-g0` suppresses the VMS request.
The frozen client observes the layout change in all 448 linked profiles.
Public comparisons report the two changed offsets with DWARF and
`UNCONFIRMED` when no debug data was emitted.

The 159-profile schedule preserves exact warning text and order along
with the rejection phase, precise error, accepted ELF, client and checker
results. Seven profiles suffice when retired-format warnings are excluded
from the projection. Both sets are independently rebuilt and compared
with all 516 reference rows.

```sh
python -m abiforge.run.compiler_debug_controls /tmp/debug-controls-full.json
python -m abiforge.run.compiler_debug_controls /tmp/debug-controls-compact.json --compact
python -m abiforge.run.compiler_debug_controls /tmp/debug-controls-artifacts.json --artifacts
python -m abiforge.run.compiler_debug_controls /tmp/legacy-formats-full.json --legacy
python -m abiforge.run.compiler_debug_controls /tmp/legacy-formats-compact.json --legacy --compact
python -m abiforge.run.compiler_debug_controls /tmp/legacy-formats-artifacts.json --legacy --artifacts
```

### Advertised-option inventory

```sh
python -m abiforge.run.compiler_option_coverage /tmp/gcc-option-coverage.json
```

The inventory counts the union of the selected native GCC's C and C++
front-end help groups and its driver, common, target, warning, optimizer,
parameter and undocumented groups. It attaches archived single-factor trials
for the matching compiler banner
and target, then runs the interaction references. Each interaction entry
links a concrete option value to the replacement profiles that used it.
Help groups can overlap. The report counts each spelling once in its totals.

GCC 14.2.0 on `x86_64-linux-gnu` advertises 1,924 unique spellings in
this scope. The C front end contributes 35 additional spellings, including
explicit C standards and the scalar-storage-order selector. With all
campaigns through enum and wchar widths and the C dialect reference,
574 spellings carry fixture evidence and 1,332 remain unresolved.
Exact C standard spellings now take
precedence over the generic `-std=<standard>` row when matching observed flags.

Another 18 spellings are terminal driver queries
in the direct replacement command. For each query the runner supplies both
valid C++ and a translation unit with `#error` and checks that neither
invocation produces a library or reaches the `#error`.

The historical progression below uses the 1,889-spelling denominator
from the C++ driver inventory. Its original baseline carried fixture
evidence for 265 spellings. The archive accounted for 246 and the
interactions added nineteen, leaving 1,606 unresolved after accounting for
the 18 terminal driver queries.

With `--abi-values`, the 1,260-build reference adds `-Wabi=` for 266
spellings with fixture evidence, 18 terminal queries and 1,605 unresolved
spellings. Adding `--prefix-maps` reports 270 spellings with fixture evidence,
18 terminal queries and 1,601 unresolved spellings. Adding
`--dependency-rules` with GNU Make reports 274 spellings with fixture evidence,
18 terminal queries and 1,597 unresolved spellings. Adding
`--intermediate-files` reports 277 spellings with fixture evidence,
18 terminal queries and 1,594 unresolved spellings. Adding `--macros` reports
281 spellings with fixture evidence, 18 terminal queries and 1,590 unresolved
spellings. Adding `--include-search` reports 285 spellings with fixture
evidence, 18 terminal queries and 1,586 unresolved spellings. Adding
`--sysroots` reports 288 spellings with fixture evidence, 18 terminal queries
and 1,583 unresolved spellings. Adding `--cxx-dialects` reports 317 spellings
with fixture evidence, 18 terminal queries and 1,554 unresolved spellings.
Adding `--cxx-features` reports 321 spellings with fixture evidence,
18 terminal queries and 1,550 unresolved spellings. Adding `--long-double`
reports 325 spellings with fixture evidence, 18 terminal queries and 1,546
unresolved spellings. Adding `--pic-pie` reports 330 spellings with fixture
evidence, 18 terminal queries and 1,541 unresolved spellings. The help
inventory keeps the measured `-no-pie` spelling in the unadvertised list.
Adding `--plt-binding` reports 332 spellings with fixture evidence,
18 terminal queries and 1,539 unresolved spellings. Adding `--data-storage`
reports 335 spellings with fixture evidence, 18 terminal queries and 1,536
unresolved spellings. Adding `--sections` reports 337 spellings with fixture
evidence, 18 terminal queries and 1,534 unresolved spellings. Adding `--lto`
reports 341 spellings with fixture evidence, 18 terminal queries and 1,530
unresolved spellings. Adding `--lto-parameters` reports 343 spellings with
fixture evidence, 18 terminal queries and 1,528 unresolved spellings. Adding
`--lto-diagnostics` reports 347 spellings with fixture evidence, 18 terminal
queries and 1,524 unresolved spellings. Adding `--tls` and `--tls-init` reports
351 spellings with fixture evidence, 18 terminal queries and 1,520 unresolved
spellings. Adding `--allocation` reports 354 spellings with fixture evidence,
18 terminal queries and 1,517 unresolved spellings. Adding `--allocation-diagnostics`
reports 357 spellings with fixture evidence, 18 terminal queries and 1,514
unresolved spellings. Adding `--lifetime` reports 359 spellings with fixture
evidence, 18 terminal queries and 1,512 unresolved spellings. Adding
`--merge-constants` reports 361 spellings with fixture evidence, 18 terminal
queries and 1,510 unresolved spellings. Adding `--dwarf-type-units` reports
365 spellings with fixture evidence, 18 terminal queries and 1,506
unresolved spellings. Adding `--split-dwarf` reports 368 spellings with
fixture evidence, 18 terminal queries and 1,503 unresolved spellings.
Adding `--debug-levels` reports 372 spellings with fixture evidence,
18 terminal queries and 1,499 unresolved spellings. Adding `--dwarf-indexes`
reports 377 spellings with fixture evidence, 18 terminal queries and
1,494 unresolved spellings. Adding `--struct-debug` reports 380 spellings
with fixture evidence, 18 terminal queries and 1,491 unresolved spellings.
Adding `--debug-retention` reports 383 spellings with fixture evidence,
18 terminal queries and 1,488 unresolved spellings. Adding `--location-views`
reports 385 spellings with fixture evidence, 18 terminal queries, and
1,486 unresolved spellings. Adding `--line-markers` reports 388 spellings
with fixture evidence, 18 terminal queries, and 1,483 unresolved
spellings. Adding `--assembler-locations` reports 390 spellings with fixture
evidence, 18 terminal queries, and 1,481 unresolved spellings. Adding
`--debug-formats` reports 393 spellings with fixture evidence, 18 terminal
queries, and 1,478 unresolved spellings. Adding `--debug-controls` reports
396 spellings with fixture evidence, 18 terminal queries, and 1,475
unresolved spellings. Adding `--legacy-debug-formats` reports 406 spellings
with fixture evidence, 18 terminal queries, and 1,465 unresolved spellings.
Adding `--multilib` reports 409 spellings with fixture evidence, 18 terminal
queries, and 1,462 unresolved spellings. Adding `--x86-addressing` reports
411 spellings with fixture evidence, 18 terminal queries, and 1,460
unresolved spellings. Adding `--code-models` reports 413 spellings with
fixture evidence, 18 terminal queries, and 1,458 unresolved spellings.
Adding `--stack-options` reports 418 spellings with fixture evidence, 18
terminal queries, and 1,453 unresolved spellings. Adding `--call-frames`
reports 423 spellings with fixture evidence, 18 terminal queries, and
1,448 unresolved spellings. Adding `--page-probes` reports 427 spellings
with fixture evidence, 18 terminal queries, and 1,444 unresolved
spellings. Adding `--stack-canaries` reports 429 spellings with fixture
evidence, 18 terminal queries, and 1,442 unresolved spellings. Adding
`--canary-guards` reports 433 spellings with fixture evidence, 18
terminal queries, and 1,438 unresolved spellings. Adding
`--stack-segments` reports 437 spellings with fixture evidence, 18
terminal queries, and 1,434 unresolved spellings. Adding `--cet`
reports 441 spellings with fixture evidence, 18 terminal queries,
and 1,430 unresolved spellings. Adding `--branch-hardening`
reports 445 spellings with fixture evidence, 18 terminal queries,
and 1,426 unresolved spellings. Adding `--fp-evaluation` reports
451 spellings with fixture evidence, 18 terminal queries, and 1,420
unresolved spellings. Adding `--fp-startup` reports 457 spellings with
fixture evidence, 18 terminal queries, and 1,414 unresolved spellings.
Adding `--fp-contraction` reports 463 spellings with fixture evidence,
18 terminal queries, and 1,408 unresolved spellings.
Adding `--numeric-warnings` reports 475 spellings with fixture evidence,
18 terminal queries, and 1,396 unresolved spellings.
Adding `--format-warnings` reports 491 spellings with fixture evidence,
18 terminal queries, and 1,380 unresolved spellings.
Adding `--switch-warnings` reports 502 spellings with fixture evidence,
18 terminal queries, and 1,369 unresolved spellings.
Adding `--array-warnings` reports 520 spellings with fixture evidence,
18 terminal queries, and 1,351 unresolved spellings.
Adding `--flexible-arrays` reports 524 spellings with fixture evidence,
18 terminal queries, and 1,347 unresolved spellings.
Adding `--packing` reports 531 spellings with fixture evidence,
18 terminal queries, and 1,340 unresolved spellings.
Adding `--enum-widths` reports 539 spellings with fixture evidence,
18 terminal queries, and 1,332 unresolved spellings.
Each measurement applies to its fixture and concrete flag values.

### Frozen source clients on Linux

The 28 cases in `model/client_contracts.py` cover 14 C17 and 14 C++17
public-header edits. Each pairs two declarations with a small client and
the expected abicheck finding kinds. The integration test builds a stripped
ELF provider for each header, compiles the same client against both with
warnings treated as errors, and compares the providers with CastXML header
evidence. For example, one C client checks the offset of a nested payload’s
trailing field, and one C++ client relies on an implicit constructor.

```bash
python -m pytest -o addopts='' tests/test_abiforge_client_contracts.py
```

## Boundaries

`tests/test_abiforge_boundaries.py` (in the abicheck repository) checks that
abiforge never imports `tests` or `pytest`, and that only `checkers/` imports
`abicheck`. That is what keeps it movable to its own repository.

## Research plan

The [compatibility-space reduction research plan](../docs/contribute/plans/abiforge-space-reduction-research.md)
collects prior work, proof obligations, experiments and acceptance criteria for
reducing validation cost beyond bounded enumeration. It distinguishes model
coverage from checker conformance and product-specific coverage.

### oneDAL SYCL consumer campaign (Linux)

The optional SDK campaign builds seven queue overloads and their host siblings
against oneDAL, withdraws the queue overloads from a generated bridge, runs
already-linked consumers, recompiles their source, and checks the exact grouped
removals through the abicheck CLI. It also compares the unchanged bridge. These
cells are independent of the plain C/C++ operator ledger.

Some kinds outside the declared operator expectations have separate
tests at the layer that exposes them. Five
`STRUCT_*` findings are checked against compiled DWARF before report
deduplication. Source replay checks `PUBLIC_TYPEDEF_TARGET_CHANGED`.
A stored baseline marked as having unreliable virtual slot order exercises
the `VIRTUAL_METHOD_ADDED` fallback. The same test checks the slot-level
finding produced by a freshly extracted baseline.


```bash
micromamba create -y -p "$PWD/sdk" -c https://software.repos.intel.com/python/conda \
    dpcpp_impl_linux-64=2025.0.4 dal=2025.2 dal-include=2025.2
python -m abiforge.run.onedal_sycl results --prefix "$PWD/sdk"
```

The execution oracle requires a SYCL device with shared USM. The JSON receipt
retains loader and compiler outcomes separately from checker verdicts.

`python -m abiforge.run.sycl_plugins OUT` exercises PI and UR inventory
changes without an SDK. It builds real ELF plugins, resolves their entry points
in a fresh process, edits the installation in place, and compares stored dumps
with the snapshot cache enabled. The fixtures exercise the exported loader
interface only.

Run both integration tests with `ABIFORGE_ONEDAL_PREFIX="$PWD/sdk" pytest -m integration tests/test_abiforge_sycl_campaigns.py`.

### Linux L2 with Clang bit-field allocation

The 268-profile Clang 19.1.1 reference pairs the positive and negative
Microsoft bit-field switches with the default and one-byte packing
spellings on Linux x86-64. It covers C11 and C++17 at `-O0` and `-O2`,
every ordered pair with repeats, and all orders of the two bit-field
switches with each packing spelling.

The seven records exercise allocation across different declared types,
same-unit packing, a field that crosses a byte boundary, zero-width
barriers after a scalar or bit-field, and an ordinary scalar record.
In Microsoft mode the narrow field and the following wider field occupy
separate storage units. A barrier after a bit-field uses its natural
alignment even when the record is built with one-byte packing. In the
mixed-width record, Microsoft mode expands the layout from four to
twelve bytes and changes the SysV integer argument and return signature.

A frozen client reads the bytes set by each individual field through
unchanged scalar functions. Raw DWARF supplies the bit offsets and
widths, and LLVM IR supplies the by-value signatures. AbiCheck compares
stripped providers and the common public header with exact compiler
options and with default header options. With exact options it reports
172 breaking profiles and 96 controls with no change. The separately
rebuilt schedules preserve all observed classes with 32 profiles
including diagnostics and 16 profiles excluding diagnostic text.

```sh
python -m abiforge.run.clang_ms_bitfields /tmp/clang-bitfields-full.json
python -m abiforge.run.clang_ms_bitfields /tmp/clang-bitfields-compact.json --reference /tmp/clang-bitfields-full.json
python -m abiforge.run.clang_ms_bitfields /tmp/clang-bitfields-artifacts.json --reference /tmp/clang-bitfields-full.json --artifacts
```

### C evidence profiles on Linux x86-64

Run seven pairs per frontend in a fresh directory. GCC builds the C17
providers and the frozen clients. GNU binutils, Clang and CastXML are
required to reproduce both runs.

```sh
python -m abiforge.run.c_contract_evidence /tmp/c-evidence-clang --backend clang
python -m abiforge.run.c_contract_evidence /tmp/c-evidence-castxml --backend castxml
```

Each run writes a checked `summary.json`. Keep these observations separate
from the main L2 denominator because they deliberately vary the inputs.

| Change | Independent observation | Expected comparison |
| --- | --- | --- |
| Pointer to a record with packing 1, 2 or 4 | Measure layout and read byte 4 from an old client | Packing 1 and 2 give a risk without flags and a field-offset break with flags. Packing 4 stays clean. |
| Unnamed argument changes from double to int | A frozen SysV caller puts 17 in XMM0 and 29 in RSI. The callee returns 29. A body-only edit still returns 17. | With `--depth source` and Clang, L4 reports `source_variadic_read_type_changed` as `COMPATIBLE_WITH_RISK` for the changed type. CastXML replay and the lower evidence profiles keep the scope note. The control reports `NO_CHANGE`. |
| Existing or new integer format | The old machine caller uses selector 1. A second client uses selector 2, rejected by the old library and accepted by the replacement. The probe includes `if`, `switch`, and a local `va_list` reader. | Clang source replay compares retained selectors. Changing the read for selector 1 reports a risk. Inserting selector 2 before selector 1 keeps the old client result and adds no variadic finding. |
| A public macro needs another argument | The old executable returns 17 but its source stops compiling. A private macro edit keeps both clients working. | L2 and L4 replay both identify the public edit and leave the control clean. |

ABI compatibility concerns how a frozen executable binds to a library and
exchanges arguments, results, and data. A variadic convention can be part of
that exchange even when the prototype says only `...`. Behavioral compatibility
asks whether supported calls continue to satisfy promises such as result values,
error handling, ownership, and callback order. These promises can change while
the machine interface stays identical. Recompilation is a separate source API
test, as the macro fixture demonstrates.

L4 compares source facts such as public header bodies and macro definitions.
L5 tracks graph relationships and helps attribute a finding to the affected
public surface. A fingerprint or graph edge is evidence about that source fact.
To establish a behavioral difference, supply a contract and an independent
observation for it. Here the old caller's register setup and result supply that
observation for the variadic protocol. The L4 check covers a single direct
`va_arg` read between `va_start` and `va_end` on the same local list, including
integer equality guards and non-fallthrough `switch` cases on one fixed
parameter. A wrapper can pass its list once to a static reader defined in the
same translation unit or a hidden reader defined in another unit of the same
linked target. The replay also handles one balanced `va_copy`, a local const
function pointer initialized directly with a known reader, and two bounded
format shapes. These are equality guards using `__builtin_strcmp` with an
explicit single-conversion format, and `__builtin_vsnprintf` with a literal
`%d`, `%i`, `%u`, `%c`, `%f`, or `%g`. The comparison requires the same public
prototype and export on both sides. It compares the explicit selectors present
in both versions. Runtime formats, multiple conversions, arbitrary pointer
targets and interposable readers remain outside these checks.

Stock CastXML 0.8.0 exposes the ellipsis and the `va_list` parameter in the
declarations. Those facts establish the declared call surface. The optional
CastXML source-contract graph also represents direct call targets and type
uses. These edges carry no selector condition or type associated with a
particular `va_arg` read. Use Clang source replay for the read comparison.
The Linux CI runs both frontend campaigns and records the old-client and
checker observations for each compatible and changed variant.

### Evidence floors for C and C++ witnesses

Run the dedicated native campaign on glibc Linux x86-64. It runs the same old
client against both sides. C and C++ field-order changes keep their ELF export
and receive an unconfirmed binary-only result. L2 reports the changed offsets.
Ownership, capacity, callback count and lifecycle each have a compatible
rewrite and a failing replacement. Clang L4 flags changes to direct calls
on parameters for the first three cases and accepts their controls. In the
lifecycle case, L4 finds a changed return after two opens and a use. The
test also runs the longer sequence with a close between the opens. L2
leaves all four unchanged.
The Linux ABI map job runs this campaign and uploads its summary.

```sh
python -m abiforge.run.c_client_contracts /tmp/c-client-contracts
```

The [Lean evidence-floor model](../formal/lean/AbiLean/CAbiEvidenceFloor.lean)
proves sufficiency and a lower bound within its finite observation model.
The native variadic and client campaigns check the projection premises. The
[exported inventory](../formal/fixtures/c_abi_evidence_floor.csv) is scoped to
these witnesses. A complete C/C++ ABI inventory is a separate goal.

### C++ virtual slots and base offsets on SysV AMD64

The generator permutes three equally shaped virtual slots and, separately,
three bases with equally sized data. The base layouts cover non-virtual bases,
direct virtual bases, and virtual bases shared by two branches of a diamond.
The diamond varies the virtual base order of `Left` and keeps the order on
`Right` fixed. Each matrix includes the
unchanged order with a revised non-virtual implementation as its compatible
control. The compiler links an old C++ client once per schedule. Its virtual
calls and base conversions expose which replacement target each old position
selects. Three queries give the reference. The first two queries reconstruct
the third because the replacement targets form a permutation.

```sh
python -m abiforge.run.sysv_cxx_permutations /tmp/sysv-cxx-reference
python -m abiforge.run.sysv_cxx_permutations --compact /tmp/sysv-cxx-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxPermutations.lean) proves that the generator
enumerates all six orders. It also proves that two queries recover the order
and detect every non-baseline order, with a lower bound of two for either task.
This reduces queries per provider. Both schedules still build every provider.
The full diamond replay also queries `Right` and checks that it returns the
baseline values for all six candidates. Lean proves that such a fixed branch
leaves the two-query lower bound unchanged for reconstructing the order.
The stripped ELF reports identify `virtual_base_offset_changed` for the
public direct virtual-base permutations on `Channel`. The other families
are unconfirmed at L0. Clang header evidence at L2 identifies the five
reordered candidates in each family and clears the controls. For a diamond
the finding names `Left`.
The [C++ obligation inventory](model/cxx_abi_scope.py) records these witnesses
and the gaps, including deeper virtual-base hierarchies, member-pointer
conversions, RTTI, non-trivial object passing, exceptions, and template emission.

### Reordering empty bases with a repeated tag

Three empty direct bases each inherit the same empty `Tag` type. The
compiler gives the three `Tag` subobjects distinct addresses. The generator
compares all six base orders to one release. GCC and Clang preserve the
four-byte size, four-byte alignment and zero payload offset in every build.
The three base addresses occupy offsets 0, 1 and 2 bytes.

The frozen client applies the released base conversion and passes the
resulting address to the replacement library. The library identifies
which of its current base paths owns that address. The fixture compares
addresses without reading through the old pointer. Each reordered profile
has at least one stale conversion even though its object geometry is
unchanged. The compatible control changes an implementation body without
changing the layout.

L0 gives no finding. L2 reports the changed base order and exact offsets
of the moved bases. The base-offset diagnostic refers to the old pointer
adjustment. Field offsets are checked independently.

```sh
python -m abiforge.run.sysv_cxx_permutations /tmp/empty-base-gcc --family empty-base-addresses
python -m abiforge.run.sysv_cxx_permutations /tmp/empty-base-clang --family empty-base-addresses --compiler clang++ --compact
```

[Lean](../formal/lean/AbiLean/SysvCxxEmptyBaseAddresses.lean) proves that two
address probes reconstruct the three paths and that fewer cannot do so,
even with the fixed geometry available. Compact mode reduces the number
of old-client address queries. The six L2 comparisons remain necessary
to preserve all six diagnostic classes. The replay holds the repeated tag
and the nonvirtual hierarchy fixed.

### Tail padding reuse at fixed size and alignment

The fixture uses two C++20 records, each with size and alignment of 16
bytes. A user-provided constructor makes the base eligible for tail
padding reuse in `ViaBase`. The replacement omits that constructor
declaration. In `ViaMember`, the reusable prefix is a
`[[no_unique_address]]` member with a user-provided constructor. The
replacement removes the attribute while keeping the prefix type.
The two changes are independent.

The frozen executable computes `payload` offsets with the released header
and compares them with the provider's own measurements on actual objects.
It uses addresses without dereferencing the stale location. Both released
offsets are 1 byte. Removing either kind of reuse moves the corresponding
field to 8 bytes and leaves `sizeof` and `alignof` unchanged. The compatible
control changes the body of an exported function and preserves both layouts.

L0 records no findings. The Clang and CastXML header comparisons at L2
identify the moved payload exactly. Clang additionally reports the data
size of each affected record changing from 2 to 9 bytes in
`tail_padding_reuse_changed`. The audit keeps each frontend's actual
diagnostic text.

```sh
python -m abiforge.run.sysv_cxx_tail_padding /tmp/tail-padding-clang /tmp/tail-padding-clang.json --compiler clang++
python -m abiforge.run.sysv_cxx_tail_padding /tmp/tail-padding-castxml /tmp/tail-padding-castxml.json --frontend castxml
```

[Lean](../formal/lean/AbiLean/SysvCxxTailPadding.lean) enumerates the four
profiles and proves that two offset queries are necessary and sufficient
for the bounded compatibility decision. Independent field-offset findings
give four L2 diagnostic classes, so all four comparisons are needed to
retain that projection. The claims cover one nonvirtual base and one
potentially overlapping member in separate fixed records.

### Reordering potentially overlapping empty members

The fixture swaps two `[[no_unique_address]]` members while keeping the
size and alignment at 4 bytes and the integer payload at offset 0.
With the same empty type, the two member addresses must remain distinct.
They swap offsets 0 and 1 when the declarations exchange places. With
different empty types, both members remain at offset 0 in either order.
Each family has an implementation-only control.

The frozen client asks the provider for the actual member offsets and
compares them with the offsets computed using the released header. A
second check compiles a released C++20 designated initializer with
`.left` followed by `.right`. Both swaps reject that source under strict
C++20. Only the repeated-type swap changes binary addresses. L0 is
unconfirmed throughout. At L2 the repeated-type swap reports both
`type_field_offset_changed` findings, and the distinct-type swap reports
`aggregate_designator_order_changed` as an `API_BREAK`. Clang and CastXML
both produce these classifications.

```sh
python -m abiforge.run.sysv_cxx_empty_members /tmp/empty-members-clang /tmp/empty-members-clang.json --compiler clang++
python -m abiforge.run.sysv_cxx_empty_members /tmp/empty-members-castxml /tmp/empty-members-castxml.json --frontend castxml --compact
```

[Lean](../formal/lean/AbiLean/SysvCxxEmptyMembers.lean) proves one
left-member address comparison sufficient and minimal for detecting the
bounded binary break. Compact mode omits the second address comparison
while retaining all four build comparisons and the source witness.
The audit preserves the compiler's source diagnostic and the complete
analyzer diagnostics. The claims cover one fixed adjacent
swap, two empty members, and one C++20 initializer in the released order.

### Swapping an empty base with a data-bearing base

The fixture swaps the direct bases of a nonaggregate `Layout`. When
`Carrier` and `Empty` share an empty ancestor, their ancestor subobjects
need distinct addresses. Placing `Empty` first moves `Carrier` from
offset 0 to 4 and moves the derived `tail` field from 4 to 8. With
distinct ancestor types, both base offsets and the field offset remain
the same in both orders. The size and alignment stay at 16 bytes.

The frozen client compares offsets from the released header with offsets
measured by the provider. L0 is unconfirmed in all four profiles. L2
reports the moved bases and field in the shared-ancestor swap. The
distinct-ancestor swap retains an order finding graded `COMPATIBLE`.

```sh
python -m abiforge.run.sysv_cxx_mixed_bases /tmp/mixed-base-audit /tmp/mixed-base-audit.json
python -m abiforge.run.sysv_cxx_mixed_bases /tmp/mixed-base-castxml /tmp/mixed-base-castxml.json --frontend castxml
```

[Lean](../formal/lean/AbiLean/SysvCxxMixedBases.lean) proves one
`Carrier` offset probe sufficient for this binary decision. Four
comparisons are necessary to retain every pair of native traces and L2
diagnostic classes. The audit checks providers built by GCC and Clang
and checked by the Clang and CastXML header frontends.

### Tail padding through nested base and member layouts

A 16-byte `Middle` inherits an aligned prefix. Two 32-byte records use
`Middle` as a base and as a member. The generator crosses two edits.
Omitting the prefix's user-provided constructor stops reuse of its
padding. Removing `[[no_unique_address]]` from the outer member stops
reuse at that boundary. The objects use constant initialization to
keep dynamic initialization imports out of the comparison.

The old executable computes addresses with the released header and
checks the provider's measurements. With both kinds of reuse, the
three field offsets are 1, 2 and 2 bytes. When prefix reuse stops, the
first two offsets move to 8 and 9. The overlapping outer member then
places its tail at 9. The ordinary outer member places it at 16
regardless of the prefix. All three records retain their sizes and
alignments.

L0 supplies no layout finding in this matrix. L2 reports field offset
moves. The two profiles that stop prefix reuse report the same fields,
but their outer-member diagnostics carry different offset operands.
The audit retains the complete findings from Clang and CastXML.

```sh
python -m abiforge.run.sysv_cxx_nested_padding /tmp/nested-padding /tmp/nested-padding.json --compiler clang++
python -m abiforge.run.sysv_cxx_nested_padding /tmp/nested-padding-castxml /tmp/nested-padding-castxml.json --frontend castxml
```

[Lean](../formal/lean/AbiLean/SysvCxxNestedPadding.lean) proves that the
outer member's tail offset detects every incompatible profile in the
fixture. Two probes recover the full layout profile. All four comparisons
are necessary to preserve the field-offset diagnostics with their operands.

### Inserting and removing a virtual base

This matrix inserts one int-sized virtual base in each of the three positions
among two retained virtual bases, and compares each pair in both directions.
The retained object layout grows from 16 to 24 bytes on insertion and shrinks
in the reverse direction. The four compatible controls keep their layouts and
change the implementation. The fixture keeps RTTI and vtables local in both
libraries so ELF export additions and removals cannot supply the answer.

```sh
python -m abiforge.run.sysv_cxx_virtual_membership /tmp/vbase-reference
python -m abiforge.run.sysv_cxx_virtual_membership --compact /tmp/vbase-compact
```

The compiler bakes the old type's size into each frozen client. The replacement
exports its own compiler's `sizeof(Channel)` result. The full replay also
reads the first retained virtual base using the old conversion. Its value
stays unchanged when the extra base is appended or removed from the end.
[Lean](../formal/lean/AbiLean/SysvCxxVirtualMembership.lean) proves that one
width query is minimal and that a schedule limited to retained-base reads
misses an appended base in this model. L2 reports `type_size_changed` and
`type_base_changed` on `Channel` in both directions. The L0 reports leave the
comparison unconfirmed.

### Changing the paths to an indirect virtual base

`Channel` inherits `Left` and `Right`. Each branch retains its own virtual
base. A third virtual base can be absent, reached through one branch, or
shared by both. The matrix includes all 16 ordered pairs of these four
layouts. It covers five additions of paths, five removals, two moves between
branches and four compatible implementation changes.

```sh
python -m abiforge.run.sysv_cxx_indirect_membership /tmp/vbase-paths-reference
python -m abiforge.run.sysv_cxx_indirect_membership --compact /tmp/vbase-paths-compact
```

Every complete `Channel` occupies 40 bytes in this fixture. Each branch's
standalone layout occupies 16 or 24 bytes and is part of the public header
contract. Frozen clients print their compiled sizes and the loaded
provider's results. The compact replay uses two branch queries. The full
replay additionally checks the complete-object size with the same frozen
executable. [Lean](../formal/lean/AbiLean/SysvCxxIndirectMembership.lean)
proves enumeration and the two-query lower bound for these three candidate
observations. L2 reports the base and size changes on the affected branches.
With RTTI and vtables hidden, L0 leaves each case unconfirmed.

### RTTI cross-casts across a shared-library replacement

The frozen caller holds a `Root*` and cross-casts to either `Left*` or
`Right*`. It calls the target's virtual method after each successful cast.
The bounded compatibility promise preserves previously successful casts.
It allows a previously unavailable target to become available. All 16
ordered pairs of the four access masks run in three modes. Each matrix includes
seven losses, five gain-only updates, and four implementation-only controls.

```sh
python -m abiforge.run.sysv_cxx_casts /tmp/cxx-casts
python -m abiforge.run.sysv_cxx_casts --compact /tmp/cxx-casts-compact
```

When the concrete class exports its RTTI descriptor, L0 reports
`rtti_inheritance_changed` for each lost target and issues a binary-breaking
verdict. This relies on the emitted direct-base access bits, even though
the export names and descriptor sizes stay stable.
When its RTTI is local and the hierarchy is declared in the public header, L2 reports
`base_class_access_narrowed` for each lost target. The current gate reports
`API_BREAK`, while the frozen client verifies the runtime loss.
When the public factory hides the concrete hierarchy, all L2 reports are
clean. L4/L5 reports the new private dependency as a contextual risk for
both compatible gains and incompatible losses. The transitions from
neither target to left only, and from both targets to left only, produce
the same source diagnostic. The frozen client sees the loss only in the
second transition.

[Lean](../formal/lean/AbiLean/SysvCxxCasts.lean) proves complete enumeration,
the source-diagnostic collision, and the minimum of two cross-cast queries.
The full replay also checks a cast to the complete object, which succeeds
throughout this fixture. The scope covers two direct, nonvirtual target
branches. Ambiguous bases, virtual bases and RTTI identity across
independently defined types remain separate obligations.

### Returned C++ member pointers on SysV AMD64

The declared fixture exchanges the order of two polymorphic direct bases of
`Owner`. A frozen client reads the representation of the returned pointer
to a field in the right base and the pointer to its virtual member.
The field offset changes between 24 and 8 bytes, and the non-null function
pointer's `this` adjustment changes between 16 and 0 bytes. The client
inspects the encodings without applying them to an object with a mismatched
layout. L2 reports the base-position and base-offset changes in both
directions. Both layout-preserving implementation controls are clean.

The hidden fixture keeps the layout and public header fixed. It combines
three data-member values (null, a left field or a right field) with three
function-member values (null, a direct function or a virtual function).
A frozen client applies each non-null result to its own correctly laid out
object. The full replay checks the Itanium encoding, including the data
null offset `-1` and the zero first word of a null function pointer.
It compares no address of a direct function and makes no assumption about
the adjustment word of a null function pointer. L2 and the collected L4/L5
reports have no findings against the released provider for the nine
candidates. Reusing each provider's observed results gives all 81 ordered
native pairs for the unchanged caller.

```sh
python -m abiforge.run.sysv_cxx_member_pointers /tmp/cxx-member-pointers
python -m abiforge.run.sysv_cxx_member_pointers --compact /tmp/cxx-member-pointers-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxMemberPointers.lean) proves the finite
enumerations. One data offset distinguishes the declared layout changes.
The hidden selector needs two observations, even if the schedule can
substitute an encoding check for a value check. The fixture covers returns
and conversion from direct nonvirtual bases. Inverse conversions and
additional inheritance levels remain open.

### Member-pointer parameters and by-value records on SysV AMD64

The transport matrix crosses two parameter forms, a one-word data-member
pointer and a two-word member-function pointer, with both orders of those
fields in a 32-byte `Packet`. Four released callers and four implementation
controls cover all 16 ordered layout pairs through the loader. The public
entry symbols stay fixed. The receiver reads a scalar marker after the
pointer argument and copies the stored field's bytes. It does not invoke
the incoming member-function pointer or apply the incoming data-member
pointer to an object.

The full replay also checks a call after five integer argument registers
are occupied. The one-word pointer fits the remaining register. The
two-word pointer goes entirely on the stack and leaves the register
available to the following scalar. For the packet, the full replay reads
the first word of the member-function field as well. The data and method
fields move, while the record's size, alignment and marker offset stay
the same. L2 reports both affected function signatures and both field
offsets when the corresponding axis changes.

```sh
python -m abiforge.run.sysv_cxx_member_transport /tmp/cxx-member-transport
python -m abiforge.run.sysv_cxx_member_transport --compact /tmp/cxx-member-transport-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxMemberTransport.lean) proves enumeration
and the minimum of two native observations, one for parameters and one for
storage, even when the two full-replay observations are available.
The compact mode also compares one case per Clang diagnostic class. A key
records the direction of change on each axis, treating both unchanged forms
as equivalent. The full replay verifies that the nine keys preserve and
distinguish the verdicts, finding kinds, symbols, old and new values, and
diagnostic text of all 16 pairs. The compact mode runs all 16 frozen client
pairs and records the comparison that supplies each case's diagnostics.
The fixture covers only these Itanium representations on SysV AMD64, the
chosen argument pressure and this flat record.

### Nested aggregates in integer and SSE registers on SysV AMD64

Three layouts of the same 16-byte wrapper supply INTEGER/SSE, SSE/INTEGER
and INTEGER/INTEGER eightbytes. The full matrix compares all nine ordered
pairs, including three implementation-only controls. The frozen client
calls an ordinary by-value entry, a second entry after six integer argument
registers are occupied, and a by-value return. The return fixture seeds the
unused result register with a distinctive value so that callers compiled
for a different register class get reproducible observations.

Switching the order of one integer and one SSE eightbyte keeps their values
in the same physical registers on the ordinary entry and on return. It
exchanges the two words when the argument goes on the stack. Replacing the
SSE payload with an integer word in the same position changes register
passing and return, while the stack entry still sees the same bytes in that
pair. L2 reports the changed field offsets or type and the aggregate class
vectors. The vector reported at the pressured argument describes the
type's classes. The frozen caller and compiler output verify its actual
stack placement.

```sh
python -m abiforge.run.sysv_cxx_nested_calls /tmp/cxx-nested-calls
python -m abiforge.run.sysv_cxx_nested_calls --compact /tmp/cxx-nested-calls-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxNestedCalls.lean) proves that one
register probe and one stack probe are minimal for these layouts, even
with the return probe available. The compact mode performs seven
comparisons and replays all nine native pairs. The full mode verifies that
the three controls share one diagnostic class and the six directed
changes have distinct diagnostics.

### Special members and invisible references on SysV AMD64

The input and result records each contain one eight-byte word. A
user-provided copy constructor on the input switches its by-value
parameter from an integer register to an invisible reference. A
user-provided destructor on the result switches its return from an
integer register to a hidden result pointer. The defaults remain
trivial, and neither edit moves fields or changes size or alignment.
The exported names use C linkage, and the callers are C++.

The frozen input caller places the address of a live guard in the word so
the upgraded indirect callee can safely read the guard during the ABI
experiment. The result caller uses initialized storage and a separate
guarded object. It checks the result bytes and, in the full audit, observes
the separate object being written when the replacement takes the first
explicit argument to be the hidden destination.

All 16 ordered pairs run through the loader. L2 attributes the parameter
transition to `accept_value` and the return transition to `Output`. The full
replay independently checks Clang LLVM IR for the invisible reference and
the position of `sret`. The compact replay uses nine comparisons and keeps
all 16 frozen-client pairs. Its comparison representatives preserve the
verdict, finding kind and symbol, old and new values, and diagnostic text.

```sh
python -m abiforge.run.sysv_cxx_special_calls /tmp/cxx-special-calls
python -m abiforge.run.sysv_cxx_special_calls --compact /tmp/cxx-special-calls-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxSpecialCalls.lean) proves enumeration
and the minimum of two native observations and nine comparisons under
the checked diagnostic projection. This matrix covers the copy-parameter
and destructor-return edits. Move-only types, deleted members, inherited
effects, and object ownership have separate obligations.

#### Composing invisible references with register pressure

The [joint model](../formal/lean/AbiLean/SysvCxxInvisibleCall.lean) uses
mixed INTEGER/SSE records. A user copy on a contained input member makes
the wrapper pass by address. A user destructor on a contained result
member selects a hidden result buffer. For a non-static member call that
takes a hidden result buffer, the result address comes before `this`.
Lean connects these decisions to the named allocator for any finite
continuation. A spilled invisible pointer takes one stack word.

The 504 cases combine both call forms, both contained-member decisions,
and every GP/SSE pressure in the declared prefix. Fifty-two representatives
are minimal for the hidden decisions and placement relative to that
prefix. The full C++17 matrix checks absolute registers and stack slots,
that the indirect lvalue argument is copied once, and that the caller
destroys the indirect result. Both GCC and Clang run the matrix. L2 sees
the change to the exposed parameter's call trait after the contained
copy is made nontrivial. A frozen client loaded with the replacement
observes the changed convention and accepts the implementation-only
control.

```sh
python -m abiforge.run.sysv_cxx_invisible_call /tmp/cxx-invisible-reduced --compiler clang++ --compact
```

### Move-only and immovable calls across GCC and Clang

The base and derived records stay eight bytes wide. They share four
constructor modes: defaulted copy and move, trivial move only, nontrivial
move only, and both copy and move deleted. The C++17 frozen clients use
prvalues so that even the immovable result and parameter can be constructed
directly. The full replay observes base and derived arguments and returns,
checks Clang LLVM IR, and repeats the calls with Clang providers.

Both compilers pass the trivial move-only case in registers. A nontrivial
move changes the parameter and result to indirect conventions. For the
immovable derived argument GCC 14 instead uses the stack, while Clang
continues to pass an invisible reference. The GCC caller distinguishes
these cases using a live guard and explicit spill arguments. This avoids
using an arbitrary register word as an address in a mismatched call.

Eight ordered pairs cross the Clang register/indirect boundary. Two more
break the GCC inherited parameter when moving between nontrivial move-only
and immovable. Clang L2 and L4/L5 report a constructor deletion or
copyability change for those two GCC transitions without reporting their
changed parameter transport.

```sh
python -m abiforge.run.sysv_cxx_deleted_moves /tmp/cxx-deleted-moves
python -m abiforge.run.sysv_cxx_deleted_moves --compact /tmp/cxx-deleted-moves-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxDeletedMoves.lean) proves that one
inherited-argument probe is minimal for detecting the ten GCC transport
changes in this matrix. The full replay checks the directional diagnostic
classes. Compact mode compares eleven representative pairs while still
replaying all 16 GCC pairs. The mixed-compiler comparison and the return
and base-argument audits run in full mode.

### Dispatch through a shared virtual root

Both branches of a C++ diamond virtually inherit `Root`. The matrix
checks three root slot transpositions in both directions and a
body-only compatible control for each choice of primary branch.
The old clients reach the same virtual root through `Left*` and
`Right*`. They check which override ran and whether its receiver
was the complete object. Clang's layout dump independently checks
the shared root offset, its installed slots and the virtual-call
lookup displacements.

The stripped provider hides the adjusting thunks and preserves its
exported names and vtable extents. L0 leaves the edits unconfirmed.
L2 reports the reordered root and derived slots. The compact client
checks `alpha` through the left branch and `beta` through the right
branch. A single method probe can miss the transposition of the other
two slots. [Lean](../formal/lean/AbiLean/SysvCxxVirtualDiamond.lean)
proves that two fixed probes suffice for this matrix. The full audit
verifies that seven diagnostic representatives cover the fourteen rows.

```sh
python -m abiforge.run.sysv_cxx_virtual_diamond /tmp/cxx-virtual-diamond
python -m abiforge.run.sysv_cxx_virtual_diamond /tmp/cxx-virtual-diamond-compact --compact
```

### Virtual dispatch during construction

The VTT witness uses the native fixture in
`tests/data/vtt_entry_target`. The provider's `D` has a shared virtual
base `V`. An assembly edit retargets VTT entry 2 from the construction
table for `L` to the address point of `V` itself. The old client
observes 20 or 10, respectively, in a callback during construction.
The complete object returns 30 in both cases.

The twelve pairs include both directions of the edit, identical-target
controls, ordinary relinking, symbolic binding and packed relative
relocations. With the construction table name retained, L0 identifies
the exact entry and its old and new logical address points. When
stripping removes that name, the identical headers leave the changed
entry unresolved even at L2. Without binary identity, the unresolved
targets make analysis assurance partial, which fails
the check when the project sets `assurance.require_complete: true`.
The frozen client's construction probe still distinguishes the two variants.

[Lean](../formal/lean/AbiLean/SysvCxxVttDispatch.lean) proves that three
comparisons cover the named diagnostic classes and that a
construction observation is needed for the bounded native cases.
The integration test replays the frozen client against all variants
and checks the named L0 and stripped L2 evidence separately.

### Independent construction and destruction dispatch

A second fixture varies two entries of the same exported VTT independently.
Entry 2 feeds a callback in `L::L` and entry 4 feeds a callback in `R::~R`.
The frozen client builds one object, calls it through the virtual base, then
destroys it through the provider. Construction observes 20 or 10, destruction
observes 40 or 10, and dispatch on the complete object always returns 30.

The four variants give sixteen ordered comparisons. Named ELF targets at L0
identify each changed slot and its direction. After stripping, the Clang L2
header witness leaves the local construction targets unresolved. The strict
analysis setting reports partial assurance for the witnessed changed pairs.
Four `-Bsymbolic` relinks independently exercise unchanged targets and traces.

[Lean](../formal/lean/AbiLean/SysvCxxVttLifetime.lean) proves that nine
comparisons are necessary and sufficient to preserve the joint diagnostics.
The [compact schedule](../formal/fixtures/sysv_cxx_vtt_lifetime_basis.csv)
is preselected from the model before building any provider.
Both lifetime observations are needed to decide compatibility from the modeled
native probes. This scope is a two-base diamond with one edited slot per phase.

### Standalone and nested sub-VTT routes

`D` derives from `M` and `Q`, while `M` derives from `L` and `R`.
The classes share virtual base `V`. The same `L` constructor runs when a
client exercises a standalone `M` or a complete `D`. It reads entry 2 of
`_ZTT1M` on the first route and entry 3 of `_ZTT1D` on the second.
Retargeting either entry changes only its route's callback from 20 to 10.
The other callbacks and complete-object dispatch are unchanged.

The same released client runs against GCC and Clang providers with each
VTT either exported or made local by the linker. Exported VTTs have
entry-target diagnostics at L0. When a primary vtable is exported and the
matching local VTT is retained in the ELF symbol table, AbiCheck records
the changed slot or the missing target evidence. Strict analysis reports
partial assurance for such a comparison. The impact on released clients
depends on which routes they use. In this fixture the client that constructs
only standalone `M` observes the same trace after a nested-only edit. The
same frozen executable observes the changed phase when it constructs `D`.
Matching local targets requires retained symbols on both sides. When a
table is available on just one side, the report records that evidence gap.
A matching `.gnu_debuglink` companion can supply the symbols for a stripped
ELF. The checker reads the VTT slots and relocations in the deployed image.
With an unlinked stripped image, a detached debug file selected by AbiCheck
can supply those symbols when both ELF build IDs are present and equal.
Lean proves that the recovered target comparison preserves the retarget
classes in this matrix. Client-specific compatibility still uses route
replay.

The [full schedule](../formal/fixtures/sysv_cxx_vtt_nested.csv) enumerates
16 ordered comparisons. The [nine-pair schedule](../formal/fixtures/sysv_cxx_vtt_nested_basis.csv)
preserves the joint direction diagnostics. [Lean](../formal/lean/AbiLean/SysvCxxVttNested.lean)
proves that both client routes are required for the bounded family and that
a static local-target edit alone cannot determine client-specific compatibility.

### Covariant returns through nonvirtual and virtual bases

The matrix varies the position of the receiver base, the position of the
returned base subobject, and the return spelling of one override. Each
comparison keeps both hierarchies fixed and changes the override between
`Token*` and `Payload*`, or uses an implementation-only control. The
receiver and result layouts independently use a primary, secondary or
virtual base. The observed offsets are 0 bytes for the primary base and
16 bytes for the secondary and virtual bases.

The frozen qualified caller links the same override symbol on both sides.
It compares the returned address with the address expected from its old
declaration. When the returned base is secondary or virtual, changing the spelling
in either direction gives this caller the wrong address. The old virtual
caller uses the stable `View*` interface and gets the correct `Token*` in
every fixture. Its audit checks the receiver address, both offsets and the
preservation of a null return. Clang object files independently expose the
receiver or covariant thunk. The virtual receiver and virtual result
case uses dynamic adjustments in both places, as encoded in the two
`v0_n24_` operands of the Itanium thunk symbol.

With a zero result offset, the qualified caller sees the same address
in both directions in this fixture. L2 grades narrowing to the derived
pointer `COMPATIBLE_WITH_RISK`. The reverse change still reports
`BREAKING`; the fixture returns the same concrete object on both sides,
while a general widening does not guarantee that property.

```sh
python -m abiforge.run.sysv_cxx_covariant_returns /tmp/cxx-covariant-returns
python -m abiforge.run.sysv_cxx_covariant_returns --compact /tmp/cxx-covariant-returns-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxCovariantReturns.lean) covers all 36
ordered comparisons and proves that one qualified-address observation
is minimal for the fixture's binary breaks. The full audit verifies
that five diagnostic classes cover the matrix. Compact mode compares one
representative per class while preserving all 36 qualified calls. It
uses the same diagnostics for fixed secondary and virtual result
adjustments. The matrix keeps the hierarchy and returned concrete object
fixed within each old/new pair.

### GNU version bindings of a C++ member function

Two GCC-linked callers freeze `Reader::read() const` at `READER_1` and
`READER_2`. A third caller resolves the unqualified mangled name with
`dlsym`. The two versions return distinguishable values. Replacement
libraries switch the default, remove one binding while retaining its
version definition, or remove both the binding and its version definition.
Changing only the default leaves both linked callers working and changes
the result of `dlsym`. Retiring the nondefault binding can break a client
even while the default lookup keeps working.

The loader reports a missing symbol when the required version definition
is present without the binding. It reports a missing version when the
definition is absent. L0 reports the binding loss in both cases and
reports a node removal only in the second. The full audit verifies the same
diagnostics and loader behavior after removing the ELF section table
without changing any loadable bytes.

```sh
python -m abiforge.run.sysv_cxx_elf_versions /tmp/cxx-elf-versions
python -m abiforge.run.sysv_cxx_elf_versions --compact /tmp/cxx-elf-versions-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxElfVersions.lean) enumerates the
12 comparisons and proves that both linked observations and the default
lookup are necessary to detect changes across all three promises. Seven
L0 comparisons cover the measured diagnostic classes. Compact mode
keeps all loader observations and omits the additional sectionless audit.

### Exported thread-local object contracts

A frozen client uses the same exported C-linkage name before and after
replacement. The matrix varies TLS versus process-wide storage, a 64 versus
32 byte extent, and a 64 versus 16 byte alignment. GCC and Clang build the
providers. GNU readelf checks each dynamic symbol and verifies that a
separate TLS object keeps every `PT_TLS` segment aligned to 64 bytes.
A frozen glibc client measures address separation and value isolation
across two threads. A second frozen executable uses an audited
`R_X86_64_TPOFF64` relocation and checks direct linking on the TLS profiles.

L0 confirms storage kind and size changes. Its address-derived alignment
finding has the same text and disposition for a move within a stable
16-byte guarantee and for a drop in the declared guarantee from 64 to
16 bytes. L2 with Clang headers accepts the placement-only control and
confirms the declaration break with `var_alignment_changed`. The JSON
report retains the full findings from both layers. The integration tests
cross-check both compilers against the [Lean export](../formal/fixtures/sysv_elf_storage.csv).

```sh
python -m abiforge.run.sysv_elf_storage /tmp/elf-storage-gcc --compiler g++ --report /tmp/elf-storage-gcc.json
python -m abiforge.run.sysv_elf_storage /tmp/elf-storage-clang --compiler clang++ --report /tmp/elf-storage-clang.json
```

[Lean](../formal/lean/AbiLean/SysvElfStorage.lean) enumerates all eight
profiles relative to one released baseline. It proves that three
observations are necessary in the allowed single-axis probe set, even
when that set includes segment alignment. All eight profiles emit
distinct L2 finding sets, so retaining all these diagnostic classes
requires eight comparisons. The replay covers initialized byte arrays
and one retained symbol name. Private C++ TLS initialization and
thread-exit notification have a separate replay below.

### Private C++ TLS initialization and thread-exit notification

One frozen C++ client links to a public C interface and starts two workers.
Each worker reads and advances its own private dynamically initialized
TLS state. The client also records whether its callback runs before
thread exit, how often it runs, and which thread calls it. After both
joins the public cleanup counter always reports two completed destructors.
The replacement can change the initial value or omit delivery independently
while retaining the destructor registration, the dynamic imports and both
exported declarations.

For these four profiles L0 is unconfirmed. Both L2 and the Clang
source replay with L4 and L5 return `NO_CHANGE`. Three profiles change
what the frozen client observes. The compatible control changes code
while retaining both promises. [Lean](../formal/lean/AbiLean/SysvCxxTlsLifecycle.lean)
proves that two probes are minimal in this matrix, even with the
cleanup count available. GCC and Clang providers are checked separately.

```sh
python -m abiforge.run.sysv_cxx_tls_lifecycle /tmp/tls-lifecycle /tmp/tls-lifecycle.json
```

This fixture covers one private TLS object per thread and callback
delivery on normal thread exit. Destructor ordering across objects or DSOs remains separate. The
early-close fixture below covers one live worker and one DSO.

### Binding an exported C++ TLS initializer

The released library exports the Itanium initialization hook
`_ZTH7cpp_tls` for a dynamically initialized `thread_local int`. The
replay generates four replacements by crossing dynamic and constant
initialization with presence and absence of the hook export. The
constant provider can retain a no-op entry point for existing
references. GNU nm and the ELF symbol table verify the frozen binding
and the replacement export. For dynamic providers, a linker version
script can hide the hook from external clients while leaving local
initialization working.

An explicitly bound client has a strong reference and is rejected
by glibc if the hook is absent. The GCC-generated wrapper in the other
frozen client tests a weak reference before its first read. That read
returns 0 when dynamic initialization is hidden and 83 when the new
TLS slot is initialized from `.tdata`. The provider's own access returns
83 in both cases. L0 reports the same removal for both cases, down to
the finding text, and suffices for the mandatory binding. L2 and the
Clang source replay with L4 and L5 also do not distinguish the two
first-access outcomes. The weak read is verified with the frozen
client.

```sh
python -m abiforge.run.sysv_cxx_tls_hook /tmp/tls-hook-audit /tmp/tls-hook-audit.json
python -m abiforge.run.sysv_cxx_tls_hook --compact /tmp/tls-hook-compact /tmp/tls-hook-compact.json
```

[Lean](../formal/lean/AbiLean/SysvCxxTlsHook.lean) enumerates the four
profiles and proves that three representatives are necessary for the
combined client observations. The native audit verifies that merging
the two retained-hook profiles preserves both client outcomes and the
full static diagnostics. Compact mode runs those three providers
against the same release. The fixture covers one unversioned name
with one provider per process. The next fixture covers versioned
initializer bindings. The two-provider interposition fixture follows it.

### GNU versions of a C++ TLS initializer

The released DSO exports `_ZTH7cpp_tls@@TLS_INIT_1` and a second binding
at `TLS_INIT_2`. The two fixture hooks initialize the same exported TLS
slot with distinct values. Both frozen importers bind to version 1. One
calls the hook explicitly with a strong reference and the other uses GCC's
weak TLS initialization wrapper. GNU readelf checks that both importers carry
a required `TLS_INIT_1` version record (`Flags: none`), including the
executable whose symbol binding is weak.

| Replacement | Frozen strong import | Frozen weak import | Default lookup |
| --- | --- | --- | --- |
| Both bindings, original default | Reads 83 | Reads 83 | Reads 83 |
| Both bindings, new default | Reads 83 | Reads 83 | Reads 97 |
| Remove binding 1, retain its version node | Undefined symbol, exit 127 | Starts and reads 0 | Reads 97 |
| Remove binding 1 and its version node | Missing version, exit 1 | Missing version, exit 1 | Reads 97 |

L0 distinguishes all four diagnostic classes. The default change reports
`symbol_version_alias_changed`. Retiring the binding reports
`symbol_moved_version_node` and retiring the version definition additionally
reports `symbol_version_node_removed`. The audit uses GCC and Clang providers
and reruns each frozen executable with the section table removed from the
replacement DSO. It also repeats the L0 comparison between sectionless images
and checks the finding text, old and new values, and compatibility decisions.

```sh
python -m abiforge.run.sysv_cxx_tls_hook_versions /tmp/tls-hook-versions /tmp/tls-hook-versions.json
```

[Lean](../formal/lean/AbiLean/SysvCxxTlsHookVersions.lean) proves that two
loader probes are sufficient and necessary to distinguish the four
profiles. It also proves that retaining all four L0 diagnostic classes
requires all four comparisons within this matrix. The fixture covers two
GNU bindings and a required version reference on glibc. It leaves true
weak version requirements and multi-DSO interposition to separate fixtures.

### Weak version requirements and worker TLS teardown

Each frozen client links the released DSO and reads TLS twice on one worker.
The strong client calls the hook explicitly. The weak client uses GCC's
external TLS wrapper. The generator copies each executable and sets only
`VER_FLG_WEAK` on its `TLS_INIT_1` requirement. It verifies both symbol
bindings and the independent version flag. GCC and Clang build the providers.

A hard version requirement and a missing node stop the executable before it
starts. With a weak version requirement, the same missing node emits a
startup warning. The mandatory hook still fails with exit 127. The weak
hook permits both reads to return zero, and the worker has registered no
destructor. Retaining the old binding produces two reads of 83 and one
destructor call after the worker exits.

A fifth provider keeps both old aliases and the old initialization value.
Its legacy hook omits destructor registration while version 2 still uses it.
The matched control has the same L0 and L2 diagnostics. Both old-client
reads still return 83, but joining the worker shows zero destructor calls
where the control shows one. The audit preserves the complete startup
diagnostics and repeats replay with sectionless provider images.

[Lean](../formal/lean/AbiLean/SysvCxxTlsWeakNeed.lean) checks all twenty client
profiles and proves that two probes distinguish the five providers. One
probe replays the hard version requirement with the weak TLS wrapper,
including teardown. The second resolves the current default hook. The
native audit runs all twenty profiles so it can check warning and error text.
Pass `--compact` to run only the two proved probes per provider. Both modes
keep the four original client controls. This matrix fixes one worker and one provider in the glibc base namespace.

```sh
python -m abiforge.run.sysv_cxx_tls_weak_need /tmp/tls-weak-need /tmp/tls-weak-need.json --compiler clang++
```

### Interposition of one TLS object across two DSOs

Both shared libraries export the same four-byte `STT_TLS` symbol and an
accessor. Two frozen clients link the same libraries in opposite
`DT_NEEDED` orders. Each checks whether the two accessors return the same
address, the initial values, and what remains visible after writing through
both pointers. The generator crosses the default GNU BFD mode,
`-Bsymbolic-functions`, and `-Bsymbolic` for each library.

With default binding or `-Bsymbolic-functions`, the trailing library
resolves its TLS references to the leading definition and the old clients
observe shared mutations. A trailing library linked with `-Bsymbolic`
instead accesses its own object. Changing only the leading library to
symbolic binding preserves sharing for that dependency order. Both the
`R_X86_64_DTPMOD64` and `R_X86_64_DTPOFF64` relocations keep naming the
same export in every provider. The symbolic dynamic flag changes the
loader lookup.

L0 emits `symbolic_binding_mode_changed` for each library that switches
to symbolic binding. The flags, interpreted together with the frozen
dependency order, predict the native results in this matrix. Standalone
reports remain `UNCONFIRMED`. The frozen clients demonstrate the change
to the shared-storage contract.

```sh
python -m abiforge.run.sysv_elf_tls_interposition /tmp/tls-interpose-audit /tmp/tls-interpose-audit.json
python -m abiforge.run.sysv_elf_tls_interposition --compact /tmp/tls-interpose-compact /tmp/tls-interpose-compact.json
```

[Lean](../formal/lean/AbiLean/SysvElfTlsInterposition.lean) enumerates the
nine profiles and proves that detecting all changes requires both link
orders. Four representatives are minimal for retaining the combined
observations. The full GCC and Clang audit checks that each representative
preserves the complete L0 diagnostic records and each old-client trace.
Compact mode compares four individual replacement libraries and replays
the four representative compositions. The fixture holds the glibc
namespace, the pair of startup dependencies and the exported symbol
constant. The next fixture covers one dynamic loading scope sequence.
Interposition of versioned TLS definitions remains a separate obligation.

### TLS interposition across glibc namespaces

One frozen launcher invokes both TLS accessors in the base namespace, in one
shared new namespace, or in two isolated new namespaces. The shared cases
reuse a frozen bridge with explicit dependency order. In the isolated case
the launcher loads the same providers separately. It measures actual link-map
identities, TLS address equality within each thread, initial values and
write visibility after a worker exits.

With ordinary binding, the first dependency supplies the shared TLS cell
in either shared namespace. With the same providers in separate namespaces,
their cells have initial values 17 and 29 and independent writes. Applying
`-Bsymbolic` to the trailing provider separates the cells in a shared
namespace. Applying it in separate namespaces preserves the old observations.
L0 still reports the same `DT_SYMBOLIC` change for that provider at either
placement. The frozen client distinguishes the context-dependent result.

[Lean](../formal/lean/AbiLean/SysvElfTlsNamespaces.lean) enumerates both
dependency orders, all three placements and all nine linker-mode pairs.
Twenty-four of the fifty-four profiles are necessary and sufficient for the
joint observations. In this matrix `-Bsymbolic-functions` has the same
TLS observations and L0 diagnostic text as ordinary binding. Both modes of
the generator run six controls against the released providers.

```sh
python -m abiforge.run.sysv_elf_tls_namespaces /tmp/tls-namespaces /tmp/tls-namespaces.json --compiler clang++ --compact
```

### Closing and reopening a DSO with pending TLS cleanup

The frozen launcher creates one worker in the base C++ runtime and opens the
provider in either the base namespace or an anchored new glibc namespace.
The anchor has no dynamic dependencies and keeps the namespace live across
provider unload and reopen. The launcher records whether the provider sees the
same address for `__cxa_thread_atexit_impl` as the base process. It also
records residency, TLS and DSO finalizer callbacks, and a DSO state marker
after reopen.

With the original registration, an ordinary base-namespace open keeps the
DSO mapped until after the worker exits. The post-join probe and close
unmap it after the TLS and DSO callbacks. Reopen reads a fresh state marker.
In the new namespace on glibc 2.41, the registration lookup resolves to a
different libc instance. The base worker's exit leaves the
callback pending. During the sampled closes and reopen the DSO stays
resident and the state marker stays armed. Skipping registration on an
ordinary open allows immediate finalization and a fresh reopen.

The generator independently varies the linked `DF_1_NODELETE` flag and
the `RTLD_NODELETE` argument. The linked flag is visible to L0. With a
base-namespace worker and a linked NODELETE provider, the same native trace
can be a regression under ordinary open and compatible under runtime
NODELETE. The released control uses the same runtime flags as the
replacement. For the hidden registration change, matched L0, L2 and
L4+L5 diagnostics leave the distinction to frozen-client replay.

[Lean](../formal/lean/AbiLean/SysvCxxTlsNamespaceClose.lean) proves that ten
of the sixteen replacement profiles preserve the joint observations and
release-relative labels. Both modes run four released controls. The scope is
one provider and one base-runtime worker, with one new namespace at most.

```sh
python -m abiforge.run.sysv_cxx_tls_namespace_close /tmp/tls-namespace-close /tmp/tls-namespace-close.json --compiler clang++ --compact
```

### TLS interposition when promoting a dlopen scope

A frozen executable has no startup dependency on either provider. It opens
the leading provider and then opens the trailing one with
`RTLD_NOW | RTLD_LOCAL`. The leading provider either stays local, opens
globally, or starts local and is promoted using `RTLD_NOLOAD | RTLD_GLOBAL`
before or after opening the trailing provider. The client checks
`RTLD_DEFAULT` visibility before and after that sequence. It then compares
TLS addresses and writes through both provider accessors.

The baseline shares storage only when the leading provider is visible
globally at the second load. Late promotion exposes the first provider
to subsequent default lookups and leaves already-resolved TLS relocations
in the trailing provider intact. Replacing the trailing provider with a
`-Bsymbolic` build removes sharing in the early-global cases and preserves
the observed separation in the local and late-promotion cases.

The same L0 finding appears for every scope with the symbolic trailing
provider. The finding only predicts compatibility for this fixture when
combined with the leading provider's visibility at the second load.
[Lean](../formal/lean/AbiLean/SysvElfTlsDlopen.lean) proves that neither
input alone decides compatibility. Three native probes preserve the full
observation of initial visibility, final visibility, and TLS sharing.
Six representatives are minimal for preserving that trace and the L0
diagnostics across the eight profiles. The full native audit verifies
each transfer on GCC and Clang builds.

```sh
python -m abiforge.run.sysv_elf_tls_dlopen /tmp/tls-dlopen-audit /tmp/tls-dlopen-audit.json
python -m abiforge.run.sysv_elf_tls_dlopen --compact /tmp/tls-dlopen-compact /tmp/tls-dlopen-compact.json
```

This fixture covers one glibc namespace, two opens in a fixed order, and
no unloading before reading both TLS addresses. Separate dynamic loader
namespaces remain a separate obligation. The next fixture covers early
`dlclose` with a live TLS object.

### Closing a DSO while a thread owns a C++ TLS object

The frozen client opens the provider, lets one worker register its C++
TLS destructor, and parks the worker while the main thread closes the
handle. The provider records thread cleanup and DSO finalization through
a callback implemented in the executable. After the close, the worker
only waits and exits. The executable never calls a saved provider
function after closing its handle. It probes residency through
`RTLD_NOLOAD` and closes each probe handle.

| TLS registration | ELF flags | During the wait after close | At worker exit and probe close |
| --- | --- | --- | --- |
| Registered | Ordinary | DSO remains loaded | TLS destructor runs. Closing the probe handle then runs the DSO finalizer. |
| Registered | `DF_1_NODELETE` | DSO remains loaded | TLS destructor runs and the DSO remains loaded. |
| Skipped | Ordinary | DSO finalizer runs and the DSO unloads | No TLS cleanup runs. |
| Skipped | `DF_1_NODELETE` | DSO remains loaded | No TLS cleanup runs and the DSO remains loaded. |

The provider compiles the same TLS registration path in every build.
Changing a private condition determines whether that path runs. The
frozen client detects changes to this decision while the L0, L2, and
source-assisted L4/L5 comparisons report identical diagnostics for
providers with the same ELF flags. L0 reports
`dynamic_loading_flags_changed` for `DF_1_NODELETE`. The source-assisted
report also records the linker option as build metadata.

[Lean](../formal/lean/AbiLean/SysvCxxTlsDlclose.lean) enumerates all four
profiles and proves that observing thread cleanup and final residency
is sufficient and minimal under the fixture's single-probe choices.
Those two observations determine the full modeled event order. The
native audit checks that order on GCC and Clang builds. The scope
covers one worker, one initial handle, a close with the worker parked,
and the explicit post-join probe close. It leaves teardown across
multiple DSOs and concurrent closes to separate fixtures.

```sh
python -m abiforge.run.sysv_cxx_tls_dlclose /tmp/tls-dlclose-audit /tmp/tls-dlclose-audit.json
```

### Closing a DSO while two workers own C++ TLS objects

The frozen client starts two workers and waits for both `arm_tls` calls
to return. The generator varies which calls register TLS destructors and
whether the provider carries `DF_1_NODELETE`. The client closes its original
handle, then joins the workers in either order. A NOLOAD probe and close
after each join measures when the DSO finalizer can run. The client also
checks the state marker after reopening the DSO.

With both destructors registered, the first join runs its callback and
leaves the provider resident. The second join runs the remaining callback,
after which the probe's close can finalize and unmap the DSO. If only the
first worker registers, the same initial hold ends at the first join. The
provider can then finalize while the second worker is alive. The second
worker has already returned from the provider before the initial close.
With linked NODELETE, the provider remains resident and reopens with its
old marker. In the unloadable case reopen sees a fresh marker.

For a fixed NODELETE flag, the observed L0, L2 and L4+L5 diagnostics are
identical for all four registration masks. [Lean](../formal/lean/AbiLean/SysvCxxTlsTwoWorkers.lean)
shows that the linker flag and initial residency do not determine compatibility.
It proves that fourteen of the sixteen replacement profiles are required for
the joint diagnostic classes, traces and compatibility labels. Both modes run
two controls against the released provider. The scope is one DSO in the base
namespace with serialized joins and probe closes.

```sh
python -m abiforge.run.sysv_cxx_tls_two_workers /tmp/tls-two-workers /tmp/tls-two-workers.json --compiler clang++ --compact
```

### Order of C++ TLS destructors across two DSOs

The frozen client loads two DSOs locally and leaves both mapped until
its workers have joined. Each worker passes a callback and the second
provider's accessor to the first provider. The first provider can
initialize its TLS object before the call, after the call, or skip its
registration. Each worker invokes the entry point twice. The client
checks that cleanup runs only once per initialized TLS object, occurs on
its owning thread, and has not begun before that thread exits.

The two retained registrations run in reverse initialization order
on the tested glibc scope. Reversing initialization changes the event
sequence from `2, 1` to `1, 2`. Suppressing the first provider's
registration leaves only event `2`, independently of the setting that
would have chosen its position. The second provider stays unchanged.
Both providers retain a TLS segment and a
`__cxa_thread_atexit` import. L0 gives no findings and the L2 and
source-assisted L4/L5 comparisons return `NO_CHANGE` across all four
profiles.

[Lean](../formal/lean/AbiLean/SysvCxxTlsTeardownOrder.lean) proves that
counting callbacks and observing the first one is a minimal schedule
within the fixture's probe choices. It also proves that three
representatives are necessary and sufficient for the four registration
profiles. The full GCC and Clang audit checks exact callback traces and
static diagnostic equality for the merged profiles.

```sh
python -m abiforge.run.sysv_cxx_tls_teardown_order /tmp/tls-order-audit /tmp/tls-order-audit.json
python -m abiforge.run.sysv_cxx_tls_teardown_order --compact /tmp/tls-order-compact /tmp/tls-order-compact.json
```

This fixture covers one TLS object per provider, ordinary worker exit,
and a non-reentrant host callback. The next fixture covers first access
to a TLS object from a destructor in the same DSO. Inter-DSO registration
during teardown and unloading an active provider remain separate.

### First TLS access from inside another destructor

A frozen client prepares two workers. Each initializes a base TLS object
and then a parent TLS object in the same DSO. Separate block-scope
`thread_local` objects let the parent first access a child while the
worker is already exiting. A private switch can suppress that access.
Another switch can initialize the child before the other two objects.
Each worker calls the public entry twice, so the trace also checks that
the child is constructed and destroyed only once in the exercised path.

| Profile | Observed sequence |
| --- | --- |
| Child first initialized during the parent destructor | Parent entry, child construction, parent exit, child destruction, base destruction |
| Child never accessed | Parent entry, parent exit, base destruction |
| Child initialized before the base and parent | Child construction, parent entry, parent exit, base destruction, child destruction |

The already initialized child keeps its earlier position in the cleanup
stack when the parent's destructor accesses it again. The native audit
checks constructor and destructor order independently on each of the
two workers. L0 reports no findings, and both L2 and the Clang source
comparison with L4 and L5 return `NO_CHANGE` for all four profiles.

[Lean](../formal/lean/AbiLean/SysvCxxTlsReentrant.lean) models the new
registration joining the pending cleanup stack. Observing whether the
child destructor ran and whether the child was initialized before thread
exit is sufficient and minimal for the stated probes. Three of the four
profiles retain every distinct native trace, and the full GCC and Clang
audit checks that this also preserves the static reports.

```sh
python -m abiforge.run.sysv_cxx_tls_reentrant /tmp/tls-reentrant-audit /tmp/tls-reentrant-audit.json
python -m abiforge.run.sysv_cxx_tls_reentrant --compact /tmp/tls-reentrant-compact /tmp/tls-reentrant-compact.json
```

This fixture covers one level of new registration at ordinary thread exit.
It leaves longer chains, registration across DSOs, and cancellation paths
to separate fixtures.

### GNU unique template statics in glibc namespaces

Two GCC-built providers define the same C++17 inline template static.
The generator crosses `STB_GNU_UNIQUE` and ordinary weak binding on each
side. It checks the dynamic symbol table before running the clients.
The released pair uses GNU unique binding and each unchanged-binding
control revises an accessor's implementation.

The frozen executable opens both providers with `RTLD_LOCAL`. The
second open uses either `dlopen` in the base namespace or `dlmopen` in a
new namespace. `dlinfo` checks the actual namespace IDs. The client
compares addresses and writes through both accessors. Two GNU unique
definitions share state in the base namespace. Weakening either binding
splits the state in that scope. Separate namespaces give separate
instances even when both definitions retain GNU unique binding.

L0 reports `symbol_binding_lost_unique` for each changed provider. Its
full findings are identical for the two loader scopes. Within this
fixture, the scope and the binding evidence together determine whether
the old shared-state contract changes.

[Lean](../formal/lean/AbiLean/SysvCxxUniqueStatic.lean) enumerates all eight
profiles and proves that all eight are needed to keep the per-provider
findings and namespace-sensitive traces together. The generator compares
each of the four replacement providers once and reuses the reports
across the eight native scenarios. The audit uses GCC for the providers
and GCC and Clang for separate frozen clients.

```sh
python -m abiforge.run.sysv_cxx_unique_static /tmp/unique-static /tmp/unique-static.json --client-compiler clang++
```

The fixture covers coalescing and state sharing across two independent
opens. Destructor scheduling and unloading require separate evidence.

### GNU unique template retention after symbol lookup

An explicitly instantiated inline static is exported by a GCC-built
provider. The generator verifies its GNU unique or weak binding, the
absence of a relocation referencing it, and the absence of an explicit
`NODELETE` flag. The frozen executable opens the DSO with
`RTLD_NOW | RTLD_LOCAL` in the base namespace.

The load-only path closes the library immediately. The lookup path
first uses `dlsym` on its handle, reads 17 and writes 43. Both paths
then test residency with `RTLD_NOLOAD` and read the value after
reopening. A GNU unique definition resolved by the lookup path stays
resident and retains 43. The load-only path and the weak replacements
unload and reopen with 17.

The two weak scenarios share the exact `symbol_binding_lost_unique`
diagnostic at L0. Only the lookup scenario changes behavior relative
to its release. [Lean](../formal/lean/AbiLean/SysvCxxUniqueRetention.lean)
proves that the binding finding and the lookup path suffice together,
and that four scenarios are necessary to preserve the full native
trace and L0 evidence. The replay reuses two binary comparisons.

```sh
python -m abiforge.run.sysv_cxx_unique_retention /tmp/unique-retention /tmp/unique-retention.json --client-compiler clang++
```

This witness covers a handle-specific lookup, one direct open, and an
explicit close in the base glibc namespace. Other roots retaining the
DSO and simultaneous closes are outside this matrix.

### Local static initialization after an exception

The provider initializes a function-local static by calling a callback in a
frozen C++ client. The client either throws on its first invocation or returns
73 immediately. The release lets a thrown exception abort initialization before
translating it to a return value of −1. The altered provider catches the
exception inside the initializer and commits −1 as the value of the static.
The compatible rebuild changes the function body and preserves the release
policy.

Each profile runs in a fresh process. The throwing client observes
`(-1, 73, 73, 2)` against the release and `(-1, -1, -1, 1)` against the
altered provider. The tuple records three call results and the number of
initializer attempts. Both candidates return `(73, 73, 73, 1)` for the
client that succeeds on its first attempt.

The public declaration, exported symbol and versioned dynamic imports are
stable. Both candidates import guard acquisition, abort and release. L0
reports `UNCONFIRMED`, and L2 reports `NO_CHANGE`. L4+L5 reports the same
result and diagnostic text for both comparisons. The receipt retains the
source findings. Under these measured projections, the evidence floor is a
frozen client.

[Lean](../formal/lean/AbiLean/SysvCxxGuardRetry.lean) proves enumeration of
the four profiles and that three representative profiles are necessary and
sufficient to preserve their full traces. After the client triggers the
initialization failure, reading the second call result suffices to classify
the change. The first result is identical for both policies. The compact run
still compares both binaries and executes the frozen release controls.

```sh
python -m abiforge.run.sysv_cxx_guard_retry /tmp/guard-retry /tmp/guard-retry.json --compiler clang++ --compact
```

This matrix covers the Itanium C++ ABI one-time construction API (§3.3.2)
with a single thread and a static local to one shared library.

### Concurrent access during local static initialization

A frozen C++ client runs two callers against a provider with a function-local
static. In the overlap profile, the first initializer blocks on a condition
variable. The executable forwards `__cxa_guard_acquire` to the actual runtime
after recording entry to the same guard by the second caller. The client
releases the first initializer after either that guard entry or the second
call's early completion. The serial profile joins the first caller before
starting the second. Each profile uses a fresh process.

The release and compatible rebuild return 73 to both callers. In the overlap
profile the second acquisition returns zero, so it reads the published value
and skips initialization. The incompatible build returns −1 while the first
initializer is blocked. Both providers still initialize exactly once, and all
later calls return 73. The source varies only the private bypass flag between
the two candidate policies, retaining the same guard imports and public header.

L0 produces `UNCONFIRMED`. L2 and L4+L5 produce `NO_CHANGE`. Each level emits
the same diagnostics for both candidates, preserved in the receipt.
[Lean](../formal/lean/AbiLean/SysvCxxGuardContention.lean) proves that the
second result alone suffices to classify these profiles. The compact replay
keeps three of four candidate runs to preserve all distinct traces and
retains both binary comparisons. The measured evidence floor is a frozen
client that exercises overlap.

```sh
python -m abiforge.run.sysv_cxx_guard_contention /tmp/guard-contention /tmp/guard-contention.json --compiler clang++ --compact
```

This matrix covers successful initialization with one waiting caller.

### Retry after an exception with a pending guard request

The contention driver also runs an exception case. The frozen client holds the
first initializer until the second caller enters the observer for the same
guard. The observer forwards to the actual runtime. The first caller then
either returns 73 or throws, according to the client profile. The harness
orders entry to the guard observer before the first initializer continues.
Whether the second thread sleeps in a kernel wait is outside the observed
contract.

When the initializer throws, the release calls `__cxa_guard_abort` once
and returns −1 to the first caller. The second acquire returns one, granting a
retry. It invokes the initializer again, publishes 73 and returns 73. The
incompatible build catches the exception inside the initializer and commits
−1. The second acquire returns zero and both callers return −1 after one
initializer attempt. With a successful first initialization, both builds
return 73 to both callers after one initializer attempt.

Both candidates keep the same public header and guard imports. L0 reports
`UNCONFIRMED`, and L2 and L4+L5 report `NO_CHANGE` with identical findings per
depth. The receipt preserves the findings alongside the actual acquisition
result, counted aborts and return values. [Lean](../formal/lean/AbiLean/SysvCxxGuardAbortWaiter.lean)
proves that three profiles preserve all four generated traces. The second
return value alone distinguishes the failure. The first return value and
second acquisition result also suffice together.

```sh
python -m abiforge.run.sysv_cxx_guard_contention /tmp/guard-abort-waiter /tmp/guard-abort-waiter.json --scenario abort-with-waiter --compiler clang++ --compact
```

The matrix covers one initial failure, one pending guard request and one
successful retry.

### Repeated guard aborts with two pending requests

The frozen client can also schedule two readers while the owner is inside
the first initializer. Both readers reach the observer for the same guard
before the owner can continue. The client configures zero, one or two initial
throws and records the actual guard acquisition result of each reader. It
sorts each reader's return value and acquisition result as a pair, so either
reader can win the next acquisition without changing the normalized trace.

With two throws, the release aborts twice. Both readers acquire the right
to initialize. One returns −1 after the second throw and the other
publishes and returns 73. A later call returns 73. In the altered build,
the owner commits −1 after the first throw. Both acquisitions return zero,
no reader repeats initialization and the later call returns −1.

The retained header and guard imports are identical across the providers.
The receipt preserves the same diagnostics for both replacements at each
depth. L0 gives `UNCONFIRMED`, and L2 and L4+L5 give `NO_CHANGE`.
[Lean](../formal/lean/AbiLean/SysvCxxGuardMultipleWaiters.lean) proves that
four representatives preserve all six generated profiles. The later call
alone distinguishes both policies across the matrix. The lower reader
result is insufficient because a compatible retry can also return −1.

```sh
python -m abiforge.run.sysv_cxx_guard_contention /tmp/guard-multiple-waiters /tmp/guard-multiple-waiters.json --scenario multiple-waiters --compiler clang++ --compact
```

The model bounds the number of pending guard requests and initial failures
to two each. It records requests at the guard observer. Kernel wait
scheduling and recursive entry are outside this matrix.

### Defined reentry through an independent guard

Two slots use separate C++ local statics behind a shared C entry point. The
frozen client's initializer calls that entry point again for its own slot or
the peer slot. The release uses a per-slot barrier to reject an active slot.
The compatible rebuild retains this policy. The altered build uses one
barrier for both slots, so it also rejects a peer that has yet to initialize.
At either starting slot the owner finishes and both slots return their cached
values on later calls.

A same-slot request returns −1 before the guard is reached. A successful
peer request acquires a different guard, runs the peer initializer once and
returns 70 or 71. The observer forwards to the actual guard runtime and
fails the fixture if a nested call requests the already active guard. The
fixture tests the API's explicit rejection policy. Direct recursive
initialization of a local static has undefined behavior under
[C++ `[stmt.dcl]`](https://eel.is/c++draft/stmt.dcl).

Both candidates retain the public declaration and guard imports. L0 gives
`UNCONFIRMED`, and L2 and L4+L5 give `NO_CHANGE`. The receipt preserves the
identical diagnostics at each depth and the different client results.
[Lean](../formal/lean/AbiLean/SysvCxxGuardReentry.lean) proves that six
representatives preserve the eight generated profiles. Comparing the nested
result with the release result suffices. Without that reference, the
requested route and whether the nested initializer ran together suffice.
A bare −1 is also the expected result for the same-slot control.

```sh
python -m abiforge.run.sysv_cxx_guard_reentry /tmp/guard-reentry /tmp/guard-reentry.json --compiler clang++ --compact
```

The matrix covers one callback and two slots in a single thread. Deeper
callback chains and mixtures with exceptions are outside this matrix.

### Guard sharing across shared libraries

Two GCC-built DSOs expose C entry points for the same dynamically initialized
C++ inline local static. The release exports both the guard and storage as
`STB_GNU_UNIQUE`. The incompatible rebuild in the common namespace localizes
only the right guard through a linker script. The compatible rebuild keeps both
exports. The ELF oracle checks the guard and storage bindings and dynamic
relocations independently of the checker.

The frozen client loads the left DSO in the base glibc namespace, then loads
the right DSO either there or in a new namespace. It runs both access orders.
In the common namespace, both entry points still return the same address.
With two guards, the second call invokes its initializer and overwrites the
value visible through the first pointer. For left-first access the first
pointer changes from 17 to 29. With separate namespaces the entry points
return different addresses, both initializers already run in the release,
and localizing the right guard preserves the observed results.

L0 suffices to establish removal of the guard export. Both L0 and L2 emit
`var_removed_elf_only` and report `BREAKING` for the localized build, including
the case where the client works in separate namespaces. Their full diagnostic
text is preserved in the receipt. The client uses only the declared entry
points. [Lean](../formal/lean/AbiLean/SysvCxxGuardSharing.lean) proves that the
export finding and observed namespace membership together determine whether
initialization changes. The second initializer's callback count also suffices
when compared with the release. All eight scenarios are necessary to retain
the combined findings and traces, and they reuse two comparisons at each depth.

```sh
python -m abiforge.run.sysv_cxx_guard_sharing /tmp/guard-sharing /tmp/guard-sharing.json --client-compiler clang++
```

The matrix fixes left-first load order with `RTLD_NOW | RTLD_LOCAL` and varies
access order separately. Preemption by a third DSO and concurrent initialization
are outside this matrix.

### Weak guard binding and first-load visibility

The weak-scope generator replaces both GCC-built providers with
`-fno-gnu-unique` builds. The old stripped libraries use `STB_GNU_UNIQUE`
for the guard and storage. The replacements use `STB_WEAK`. ELF inspection
checks that all four variants retain dynamic data relocations to both symbols.
The compatible rebuild retains `STB_GNU_UNIQUE`. The client varies which DSO
is loaded first, whether that load is global and which entry point runs first.
The second load is always local and both loads are eager in the base namespace.
The executable checks visibility with `dlsym(RTLD_DEFAULT, ...)` and resolves
the actual storage owner with `dladdr`.

The unique providers share the first-loaded storage and initialize once.
The weak builds preserve that behavior when the first load is global. When
both loads are local, the weak providers have different addresses and both
initializers run. With left-first access the second result changes from 17
to 29. Reversing access order changes which initializer wins while the two
unique providers still use the first-loaded storage.

L0 reports `symbol_binding_lost_unique` for both symbols in each weakened
DSO. The L2 header-scoped verdict is `NO_CHANGE`. The main L2 diagnostics
show the undeclared exports, while the two binding changes are retained under
`surface_scope.out_of_surface_changes`. The receipt retains the exact text
at both levels. Under this loader model,
[Lean](../formal/lean/AbiLean/SysvCxxGuardWeakScope.lean) proves that the
binding finding and verified first-load visibility together classify
compatibility. The frozen client's storage address comparison also suffices
in this matrix. All sixteen profiles are needed to preserve joint loader
traces and checker findings. The profiles reuse four comparisons per level.

```sh
python -m abiforge.run.sysv_cxx_guard_sharing /tmp/guard-weak-scope /tmp/guard-weak-scope.json --scenario weak-scope --client-compiler clang++
```

This matrix changes the binding of both DSOs together.

### Mixed weak and unique guard bindings

This extension varies each of the two providers independently and retains
both load orders, both call orders and both choices of first-load visibility.
In addition to the storage addresses returned by the API, the frozen client
reads the relocated guard pointer from each provider's `R_X86_64_GLOB_DAT`
slot after eager loading. It uses `dladdr` on the resolved address to identify
which provider owns the guard. The client still checks the initializer counts
and return values.

Under either mixed pairing, the local-only loads give the two DSOs different
guard and storage addresses and each initializer runs once. If the first load
is global, the second DSO uses the first-loaded guard and storage and only
the first caller initializes. The result holds when the first-loaded provider
is weak and the second provider is unique. The unique/unique control
coalesces under both visibility choices.

L0 retains both loss-of-unique findings for the modified side. L2 reports
`NO_CHANGE` and retains their text in the filtered diagnostic section.
[Lean](../formal/lean/AbiLean/SysvCxxGuardMixedScope.lean) proves that the
per-side findings together with observed loader scope determine compatibility.
Either side's finding alone, even with scope, is insufficient. Comparing the
relocated guard addresses suffices within these profiles. Thirty-two
profiles are necessary to retain the full joint diagnostic and runtime
traces, using the same four comparisons per level as the uniform generator.

```sh
python -m abiforge.run.sysv_cxx_guard_sharing /tmp/guard-mixed-scope /tmp/guard-mixed-scope.json --scenario mixed-scope --client-compiler clang++
```

This matrix changes the guard and storage binding together within each DSO.
Independent guard and storage binding changes, different loader namespaces
and a third preempting DSO are outside this matrix.

### Independent guard and storage preemption by a third provider

The frozen client loads a third provider first, either locally or globally.
It then eagerly loads two unchanged local DSOs with weak guard and storage
definitions. The third provider always has the same declared marker function.
Generated replacements expose the guard, storage, both, or neither. ELF
inspection checks the third provider's exported objects and the weak DSOs'
data relocations. The client records actual guard and storage targets,
initializer counts and the values read through both requested pointers.

With a globally visible third provider, a guard export alone makes the
second call skip initialization of its separate zero-initialized storage.
A storage export alone makes both initializers run against the same storage,
so the second overwrites the value read through the first pointer. With
both exports, the second call returns the first initialized value.
A locally loaded third provider preserves the baseline in every profile.
Both call orders are generated.

L0 records the added object symbols and L2 reports
`COMPATIBLE_WITH_RISK` when new ELF-only exports appear. The receipt
preserves their diagnostic text. In this matrix the same static findings
apply whether the third provider is loaded locally or globally.
[Lean](../formal/lean/AbiLean/SysvCxxGuardThirdScope.lean) proves that the
added exports and verified scope suffice together. With a frozen client,
reading the second result and rereading the first pointer after the second
call suffices. Either observation on its own misses one partial
preemption case. All sixteen profiles are necessary to retain joint
diagnostic and runtime observations, reusing four comparisons per depth.

```sh
python -m abiforge.run.sysv_cxx_guard_third_scope /tmp/guard-third-scope /tmp/guard-third-scope.json --client-compiler clang++
```

The scope is Linux x86-64 glibc, an eagerly loaded third provider in
the base namespace and two subsequent weak DSOs.

### Timing of a third provider after eager relocation

A second third-provider matrix fixes both weak consumers to eager local loads
in the base glibc namespace. The third DSO contains a preinitialized guard
and storage holding 41. The release and compatible rebuild keep both
symbols hidden. The altered rebuild exports both. The frozen client varies
third-provider visibility, its position before, between or after the two
consumer loads, and consumer call order. All calls take place after the
loads have finished.

Immediately before and after loading the third DSO, the client compares the
actual guard and storage relocation targets of each consumer already loaded.
It checks no prior relocations for the early load, two for the intervening
load and four for the final load. The globally exposed provider supplies
both consumers when loaded first. When loaded in between, the left DSO
retains its existing targets and returns 17. The right DSO resolves to the
third provider and returns 41. A final load preserves all four targets,
so the two consumers still return 17 and 29. A local third load preserves the
baseline at every position.

L0 reports the two added objects and L2 reports `COMPATIBLE_WITH_RISK` for
the same exposed binary at every load position. The receipt carries the full
diagnostics and measured traces. [Lean](../formal/lean/AbiLean/SysvCxxGuardLoadTiming.lean)
proves that the added export finding and observed visibility need the load
position to classify compatibility. For an old client, the right consumer's
result alone suffices in this matrix. Twenty-three of the twenty-four candidate profiles preserve all joint
findings and candidate traces, reusing two static comparisons per depth.
The early global replacement produces identical traces in both call
orders. The compact report retains both distinct release control traces.

```sh
python -m abiforge.run.sysv_cxx_guard_third_scope /tmp/guard-load-timing /tmp/guard-load-timing.json --scenario load-timing --client-compiler clang++ --compact
```

The matrix fixes left-before-right eager loading. Lazy function binding,
changes in the consumers themselves and competing third providers are
outside its scope.

### A late function provider and a local static initializer

The consumer calls an unversioned initializer function through a SysV x86-64
`R_X86_64_JUMP_SLOT`. Its `DT_NEEDED` fallback returns 17. The consumer and
its fallback enter the base glibc namespace with local scope. A late DSO
keeps the same public marker declaration and either hides or exports an
initializer returning 41. The client varies late visibility and chooses
eager binding, an untouched lazy PLT slot, or a lazy slot invoked once
before the late load. The harness clears `LD_BIND_NOW` for replay so the
requested load mode controls eager binding.

The client reads actual relocation targets and identifies their owners with
`dladdr`. The PLT slot keeps its pre-load target across the late load itself.
On the first invocation of an untouched slot, a globally visible new export
takes priority over the local fallback and the static stores 41. The other
profiles store 17. In every profile the guard and storage retain their
eagerly installed address throughout loading and initialization.

The late export produces an L0 function addition and an L2
`COMPATIBLE_WITH_RISK` verdict. Reports preserve the exact diagnostic text.
[Lean](../formal/lean/AbiLean/SysvCxxGuardLazyPlt.lean) proves that the export
finding, global visibility and the unresolved slot together determine
compatibility. The lazy load flag cannot distinguish an untouched slot
from one that has already resolved. A single cached value suffices for an
old client in this matrix. All twelve profiles are necessary to preserve
joint static and native traces, reusing two comparisons per depth.

```sh
python -m abiforge.run.sysv_cxx_guard_lazy_plt /tmp/guard-lazy-plt /tmp/guard-lazy-plt.json --client-compiler clang++
```

This matrix covers one unversioned PLT function and one late provider.

### Versioned late PLT initializer

A second matrix links the retained consumer against `guard_seed@@SEED_1` in
its local fallback DSO. The ELF oracle verifies the consumer's
`R_X86_64_JUMP_SLOT` requirement for `guard_seed@SEED_1` and the version
need on the fallback DSO. The late provider retains both version nodes and
varies the exported function: absent, `guard_seed@@SEED_2` only,
`guard_seed@@SEED_1` only, or `guard_seed@SEED_1` together with
`guard_seed@@SEED_2`. The runner checks the actual versioned dynamic
symbols, including their default markers.

Only an unresolved call in the presence of a globally visible late
`SEED_1` definition chooses the late initializer and stores 41. The wrong
version leaves the consumer on its local fallback at 17. For the dual
provider, `dlsym` on its own handle returns the default `SEED_2`
implementation, which returns 73. The retained consumer still chooses the
non-default `SEED_1` and stores 41. The fixture records explicit
`dlvsym` observations separately from the consumer compatibility decision.

L0 records a function addition and L2 reports `COMPATIBLE_WITH_RISK` for all
three nonempty exports, with identical diagnostic text. The receipt keeps
that text and separate version-definition evidence.
[Lean](../formal/lean/AbiLean/SysvCxxGuardVersionedPlt.lean) proves that the
requested version, visibility and an unresolved slot together determine
compatibility. Name-only and default-version observations are both
insufficient even with visibility and slot state. A single cached value
suffices in this matrix. All twenty-four profiles are necessary for the
joint static and native traces and reuse four comparisons per depth.

```sh
python -m abiforge.run.sysv_cxx_guard_lazy_plt /tmp/guard-versioned-plt /tmp/guard-versioned-plt.json --scenario versioned --client-compiler clang++
```

The matrix covers two fixed GNU version nodes and one late DSO in the base
glibc namespace.

### Versioned PLT binding across a concurrent guard retry

This extension retains the `guard_seed@SEED_1` consumer and the same four late
provider variants. It varies local or global scope, `RTLD_NOW` or a cold
`RTLD_LAZY` slot, and whether the first initializer succeeds or throws.
The frozen executable pauses the first initializer inside the selected seed
function until a second thread reaches the observer for the same guard.
Both wrappers forward to the native runtime. The fixture observes a pending
guard request and bounds the model at that point, independently of kernel
sleep scheduling.

On success the first thread publishes the seed value and the second guard
acquisition returns zero. On failure `__cxa_guard_abort` lets the second
acquisition return one. That thread retries through the PLT slot already
resolved by the failed initialization. The global matching late export
produces 41 in both attempts when the slot started cold. The controls use
the fallback value 17. The receipt retains the PLT owner inside both seed
attempts, guard aborts, acquisition results, data relocations and the
separate default and explicit-version lookups. The trace excludes the
latter lookups when comparing the retained consumer behavior.

The late export produces the same L2 `COMPATIBLE_WITH_RISK` finding
regardless of which thread eventually publishes the value.
[Lean](../formal/lean/AbiLean/SysvCxxGuardConcurrentPlt.lean) proves that a
guard abort preserves the selected PLT target in this matrix. The waiting
caller's result alone suffices to classify the change. The first caller
returns −1 for both builds after an exception. All thirty-two profiles
preserve the joint report and runtime observations and reuse four binary
comparisons per depth.

```sh
python -m abiforge.run.sysv_cxx_guard_concurrent_plt /tmp/guard-concurrent-plt /tmp/guard-concurrent-plt.json --client-compiler clang++
```

The matrix has one guard, one PLT slot, one pending caller and at most one
failed initializer. Concurrent resolution of different PLT slots and
multiple competing global providers are outside its scope.

### Named version needs before PLT resolution

A frozen consumer retains its hard `DT_VERNEED` requirement for
`SEED_1` from `libfallback.so` and the `guard_seed@SEED_1` lazy
relocation. The candidate needed provider either retains the original export,
keeps an empty `SEED_1` node and moves the function to `SEED_2`, or
removes the `SEED_1` node and moves the function. The SONAME and header
remain stable. A separate unmodified DSO can supply `guard_seed@SEED_1`
globally before consumer loading or after loading but before its first call.

Removing the node makes `dlopen` reject the named dependency under both
`RTLD_NOW` and `RTLD_LAZY`, even with the alternate definition visible.
Keeping the node while moving the symbol permits a lazy load. The first call
fails when there is no matching definition and succeeds when the alternate
provider appears in time. An eager load requires the alternate definition
to be visible already. The frozen client records successful load and call
markers separately, keeps the glibc error text and checks the resolved PLT
owner after a successful call.

L0 and L2 identify the symbol version move for both changed providers.
They report removal of the version node only when the node itself is gone.
The two changed providers yield `BREAKING`. Runtime rescue is conditional
on the deployment scope and binding phase. [Lean](../formal/lean/AbiLean/SysvCxxGuardNeededVersion.lean)
proves that the named-node finding classifies this load gate and that a
successful load alone is insufficient for the symbol contract. The combined
findings, binding mode and rescue timing determine compatibility.
The compact run uses nine candidate representatives for eighteen profiles,
with six independent release controls and three comparisons per depth.
Both reports preserve the exact diagnostic text.

```sh
python -m abiforge.run.sysv_cxx_guard_needed_version /tmp/guard-needed-version /tmp/guard-needed-version.json --client-compiler clang++ --compact
```

The matrix uses strong version needs, a retained SONAME, one named
dependency and one optional global rescue in the base glibc namespace.
Weak version needs and alternate SONAME resolution are outside this matrix.

### Unversioned fallback for a named version need

A frozen consumer still needs `guard_seed@SEED_1` from `libfallback.so`.
The generator replaces the named provider with the retained versioned export,
an unversioned export with no `DT_VERDEF` table, no export and no table,
or an unversioned export with an empty `SEED_1` or `SEED_2` node.
Two frozen executables test the same unchanged consumer. One uses
`dlopen` with eager or lazy binding and optional global rescue. The
other brings in the consumer through its own `DT_NEEDED` at startup.

The unversioned export without a table returns 17 along both paths. Startup
prints `no version information available` while `dlopen` is silent.
The empty `SEED_1` node with an unversioned export returns 17 without the
startup warning. The empty `SEED_2` node causes a hard version-need failure
even when a matching global rescue is already loaded. With no table and no
export, the lazy startup client enters main and fails on the first call.
A matching global provider can still rescue the dlopen path before its PLT
call. The report retains warnings and fatal loader diagnostics separately
from the frozen client's call result.

L0 and L2 report the removal of the `SEED_1` node for the plain provider
even though glibc accepts its unversioned function. The receipt preserves
the exact wording. In this matrix,
[Lean](../formal/lean/AbiLean/SysvCxxGuardUnversionedNeed.lean) proves that
the presence of version definitions and the requested node together classify
the hard version gate. Seventeen dlopen representatives preserve thirty
candidate profiles while keeping all six frozen release controls. The
startup client runs all five shapes separately.

```sh
python -m abiforge.run.sysv_cxx_guard_unversioned_need /tmp/guard-unversioned-need /tmp/guard-unversioned-need.json --client-compiler clang++ --compact
```

The fixture covers one strong version need, one retained SONAME and one
optional rescue in the base glibc namespace. Its unversioned selection and
warning behavior are scoped to that loader.

### A provider with its own transitive version need

The frozen consumer requires `guard_seed@SEED_1` from `libfallback.so`.
Every fallback variant in this matrix calls `aux_seed@AUX_1` from
`libaux.so` through a PLT slot. ELF inspection checks both named needs,
both symbol relocations and each library's version definitions. In the
needs-only variant, `libfallback.so` exports an unversioned `guard_seed`
and contains `DT_VERNEED` and `DT_VERSYM`. It lacks `DT_VERDEF`.

With the original auxiliary library, the needs-only fallback returns 17
through both the `dlopen` and startup paths. Startup prints a warning for
`libfallback.so`. If both providers supply unversioned definitions,
startup warns about both while the old call still returns 17. The
`dlopen` runs stay silent in these successful profiles.

The fallback retains its own strong `AUX_1` need throughout. An auxiliary
library defining only `AUX_2` causes an immediate named-node rejection.
Keeping `AUX_1` and moving `aux_seed` to `AUX_2` fails during the eager
load or at the first lazy call. The receipt keeps native phases and error
text, separately from the L0 and L2 comparisons of each provider.
L2 reports a removed `SEED_1` node for the needs-only replacement even
when the old call succeeds.

[Lean](../formal/lean/AbiLean/SysvCxxGuardTransitiveNeed.lean) proves the
insufficiency of `DT_VERNEED` and `DT_VERSYM` for predicting the named
version gate. The paired version-definition and export facts suffice in
the measured chain. The compact replay uses eighteen of twenty-four
`dlopen` profiles, reusing seven provider comparisons at each depth.
All twelve startup pairs are observed separately.

```sh
python -m abiforge.run.sysv_cxx_guard_transitive_need /tmp/guard-transitive-need /tmp/guard-transitive-need.json --client-compiler clang++ --compact
```

This matrix covers two strong version needs along a fixed dependency
chain in the base glibc namespace. Weak version needs, extra providers
and changes in the dependency traversal order are outside its scope.

### Weak version requirements and weak imports

The native generator compiles both strong and weak `guard_seed@SEED_1`
references and freezes the consumer DSOs and launcher against the released
provider. For each reference binding, it also makes a fixture copy with
`VER_FLG_WEAK` set on the named requirement. The audit verifies the single
byte change, the exact versioned import, and the `R_X86_64_GLOB_DAT` relocation.

When the named provider drops `SEED_1`, a hard requirement rejects the load
even if a global DSO can supply the symbol. A weak requirement allows lookup
to proceed. Without a supplier, a strong import still rejects the load and a
weak import yields a null slot. The client then returns its fallback value
91 instead of the released value 17. A matching DSO loaded globally before
the consumer supplies the reference and preserves the old result for the same
load order. L0 facts from the named provider and consumer suffice for the
version gate in this matrix. Frozen-client replay checks the value, actual
relocation owner and loader diagnostic.

[Lean](../formal/lean/AbiLean/SysvCxxGuardWeakNeed.lean) enumerates the 24 profiles
and proves that 22 preserve the modeled joint ELF and runtime evidence.
Native audit mode compares the full diagnostic text across equivalent profiles.
Both modes replay eight release controls. The matrix fixes glibc's base
namespace and one eager GOT relocation, with a versioned provider and at
most one preloaded global supplier.

```bash
python -m abiforge.run.sysv_cxx_guard_weak_need /tmp/guard-weak-need /tmp/guard-weak-need.json --client-compiler clang++ --compact
```

### Virtual destructor variants and deallocation

The fixture has a virtual base, a polymorphic base, `Derived` and a further
`Leaf` that exercises the base variant of `Derived` during destruction.
The initial library exports the deleting, complete-object and base variants
`D0`, `D1` and `D2`. The visibility matrix retains every subset of the
three names. Each frozen linked witness takes the address of one variant
with an eager ELF relocation. The loader rejects a missing name. The frozen
virtual calls still succeed after changing a variant's visibility because
the provider retains the vtable entries and the local implementations.

The full ownership replay distinguishes a virtual destructor call on a
placement object from `delete` through the base pointer. It checks the order
of cleanup, one destruction of the virtual base, and the size delivered to
the class-specific deallocator. In the hidden-policy matrix, an implementation
can skip the placement cleanup notification or defer the storage release
to the provider's drain call. The declarations and exports stay identical.
L2 and collected L4/L5 reports have no findings against the released
provider. The old client measures both promises and the full replay
also checks a leaf's destruction trace. Deferred allocations are drained
after each observation.

```sh
python -m abiforge.run.sysv_cxx_destructors /tmp/cxx-destructors
python -m abiforge.run.sysv_cxx_destructors --compact /tmp/cxx-destructors-compact
```

[Lean](../formal/lean/AbiLean/SysvCxxDestructors.lean) proves the
enumerations, the minimum of three symbol lookups for arbitrary visibility
subsets, and two old-client observations for the hidden policy changes. The
same four measured policy states give all 16 ordered behavioral pairs
through the unchanged frozen client. Symbol removals are checked at L0.
Replacing an allocator, aligned deletion and array ownership remain separate
obligations.

### Secondary-base destructor thunks

`D` has primary base `P` and secondary base `R` at byte offset 8. GCC and
Clang emit separate complete and deleting destructor thunks for `R`. A
linker visibility matrix hides each subset of the two thunk names. Frozen
executables that reference the names receive an eager loader error for a
hidden name. The old client's virtual calls through `R` still exercise the
same slots and lifetime trace. L0 reports the exported thunk set change.

A second matrix retains the declarations and exports and changes only the
secondary destructor slots. The frozen client distinguishes explicit
virtual destruction on a placement object from deletion of an owned object
through `R*`. Deletion checks the complete-object address and size received
by the deallocator. Deletion through `P*` is the independent control. A
provider that retargets the secondary slots to equivalent routines preserves
the client trace. All variants share the same C++ source input. The secondary
slot targets change in the generated assembly.

For Linux x86-64 ELF, AbiCheck can locate the two slots when both images
export the same thunk pair and at least one secondary address point names
that pair in its first two slots. The comparison matches the same RTTI,
offset-to-top and address point in exported vtables of equal size. For
fixed thunks, the encoded adjustment must agree with the offset-to-top.
A verified debug companion can restore a local target's name after
stripping. Changed or unresolved targets make strict analysis partial.
The frozen client establishes the behavior of each route.

In the virtual-base variant, GCC and Clang emit
\`_ZTv0_n24_N1DD1Ev\` and \`_ZTv0_n24_N1DD0Ev\`. The encoded −24 displacement
selects a vcall word. The secondary address point has offset-to-top −8,
and the destructor slots are at bytes 64 and 72. The detector identifies
these slots by the exact exported thunk pair. The fixture holds vcall
words constant and varies the two slot targets independently. Its four
providers yield
[16 ordered comparisons](../formal/fixtures/sysv_cxx_secondary_destructors_virtual.csv)
and [nine directional classes](../formal/fixtures/sysv_cxx_secondary_destructors_virtual_basis.csv).

A separate matrix preserves the thunk targets, declarations and exports while
editing the signed vcall word at byte 40 from −8 to +8. The same old client
observes which of two live complete objects receives each destructor. The
provider checks the deletion address and size before releasing the shared
backing allocation. The unchanged word also passes after relinking. Strict
L2 identifies the changed word and reports partial assurance. A stored
snapshot missing the optional word also reports partial assurance for distinct
images when the secondary pair is anchored. The behavior floor for this class is frozen-client
replay. [Four ordered edits](../formal/fixtures/sysv_cxx_secondary_destructors_vcall.csv)
reduce to [three directional classes](../formal/fixtures/sysv_cxx_secondary_destructors_vcall_basis.csv).
Both routes are tested on GCC and Clang. Either route alone distinguishes the
two receiver settings in this shared-word matrix. The reader requires the
destructor pair immediately after the secondary address point.

[Lean](../formal/lean/AbiLean/SysvCxxSecondaryDestructors.lean) proves that
both thunk lookups and both secondary client routes are necessary in their
respective matrices. The [16 ordered comparisons](../formal/fixtures/sysv_cxx_secondary_destructors.csv)
reduce to [nine directional classes](../formal/fixtures/sysv_cxx_secondary_destructors_basis.csv).

### Vcall words used by ordinary virtual methods

A separate GCC and Clang fixture puts a virtual method before the destructor
pair. The named method thunk remains in slot 80 and uses the vcall word at
byte 56. Editing that word from −16 to +8 changes the old client's return
from 101 to 202 by selecting a different live object. An unchanged word
passes after relinking. Strict L2 reports partial assurance if the word
changes or its anchor is unavailable. The frozen client establishes the
behavior. Lean proves one call per comparison and
[three directional comparisons](../formal/fixtures/sysv_cxx_secondary_method_vcall_basis.csv)
suffice for the [four ordered edits](../formal/fixtures/sysv_cxx_secondary_method_vcall.csv).
The reader follows consecutive relocated slots from a secondary RTTI
header and requires an exported ordinary non-covariant thunk whose target
is also exported. Hidden thunks, slots beyond an unrelocated word,
construction vtables and result adjustments need separate witnesses.

### Receiver and result adjustments of a covariant thunk

GCC and Clang retain the same exported thunk and declarations in four
providers. The thunk reads the receiver word at displacement −32 from the
secondary address point and the result word at displacement −24 from the
result's primary address point. The two edits independently replace −24
with +8 at byte 40 of the factory vtable and +16 with +48 at byte 0 of the
result vtable. A frozen old client receives four distinct live `Token`
subobjects, observing 101, 202, 301 and 402. It also checks that a separate
virtual call preserves `nullptr` in all four providers. An independently
linked provider with both original words preserves the trace.

AbiCheck anchors the receiver word through the secondary RTTI header and
the actual relocated slot naming the exported covariant thunk. The
result word is anchored through the declared return-type identity, the
direct virtual-base RTTI descriptor and the result's primary address
point. For distinct ELF images, a changed or unavailable anchored word
leaves strict L2 assurance partial, with separate diagnostics for each
side of the thunk. An exported covariant thunk or a local thunk matched
in the same secondary slot on both sides can supply the result path.
Other dynamic result types and construction vtables still need separate
evidence.

The [joint matrix](../formal/fixtures/sysv_cxx_covariant_adjustments.csv)
has sixteen ordered edits. Its [nine directional comparisons](../formal/fixtures/sysv_cxx_covariant_adjustments_basis.csv)
are minimal. One non-null call identifies both adjustment choices in
this model. The native replay builds all four providers, checks all
sixteen trace pairs, and compares the nine selected pairs in AbiCheck.
The [result-only submatrix](../formal/fixtures/sysv_cxx_covariant_vbase.csv)
still reduces to [three directional comparisons](../formal/fixtures/sysv_cxx_covariant_vbase_basis.csv).

### Local covariant receiver thunks

The receiver comparison also accepts a local covariant thunk when its
exported method is retained and a unique symbol name matches the live
secondary slot's relocation to executable bytes. A verified debug file
can supply that name. The receiver word and relocations come from the
shared library. The replay localizes the thunk while retaining the wrapped
method and checks the original, relinked, and adjusted providers on GCC
and Clang.

The fixture replaces a valid companion at the same path to verify that
cached ELF metadata does not retain the old name. It also links a foreign
companion with its correct CRC and verifies that the live build ID rejects
it. When one side supplies a valid anchor and the other side cannot match
it, strict L2 reports partial assurance. Without names on either side,
this detector has no receiver anchor. The frozen client distinguishes the
two settings in either case.
[Four ordered edits](../formal/fixtures/sysv_cxx_local_covariant_receiver.csv)
reduce to [three directional comparisons](../formal/fixtures/sysv_cxx_local_covariant_receiver_basis.csv).

### Local covariant result thunks

The result replay changes only the direct virtual-base word in the result's
primary vtable while all covariant thunks remain local. The wrapped method
remains exported and the local thunk must be named at the same backed
secondary slot and address point in both images. AbiCheck then uses the
declared result type and its exported RTTI layout evidence as for the
exported thunk. When a companion is rejected, the unmatched receiver slot still
leaves strict L2 partial, but the checker cannot attribute that result
word to a retained local thunk.
[Four ordered edits](../formal/fixtures/sysv_cxx_local_covariant_result.csv)
reduce to [three directional comparisons](../formal/fixtures/sysv_cxx_local_covariant_result_basis.csv).
The frozen client checks both the adjusted non-null return and preservation
of `nullptr`.

The local result RTTI replay keeps the thunk and the result's primary vtable
exported and makes the result's RTTI descriptor local. The live symbol table
or a verified debug companion supplies the descriptor's name and section
range. AbiCheck reads the descriptor, relocations and adjustment word from the
live ELF. The local descriptor contributes only virtual-base word evidence. A companion with a
bad CRC or a different build ID leaves the result adjustment unresolved.
[Four ordered edits](../formal/fixtures/sysv_cxx_local_covariant_result_rtti.csv)
reduce to [three directional comparisons](../formal/fixtures/sysv_cxx_local_covariant_result_rtti_basis.csv).

A direct virtual base can also have local RTTI. The result descriptor's live
relocation must point to the exact address of a uniquely named local RTTI
object. With an exported base vtable, the evidence covers both an exported
and a local result descriptor. AbiCheck records the virtual-base
word without adding public RTTI access or nonvirtual offsets from that
descriptor. The [four edits](../formal/fixtures/sysv_cxx_local_covariant_base_rtti.csv)
reduce to [three comparisons per result visibility](../formal/fixtures/sysv_cxx_local_covariant_base_rtti_basis.csv).

A local base vtable can be absent from the dynamic symbol table when the
base has leaf RTTI. AbiCheck verifies the live `__class_type_info` header
and follows the relocated name pointer. The live NUL-terminated encoding
must agree with the verified local RTTI symbol. The native case uses
both an exported type-name symbol and a local type name, with a corrupted
name control that keeps the verified companion. The
[four edits](../formal/fixtures/sysv_cxx_local_covariant_leaf_rtti.csv)
reduce to [three comparisons per name visibility](../formal/fixtures/sysv_cxx_local_covariant_leaf_rtti_basis.csv).

The local base can also have SI or VMI RTTI. AbiCheck checks the live runtime
descriptor kind, descriptor size, and relocated type name. Direct base
entries must be consistent with the descriptor shape and resolve to named
RTTI. The VMI control changes only the live count and invalidates this
anchor. These checks identify the direct virtual base of the covariant
result. They do not use that base's ancestors as layout evidence. The
[four edits](../formal/fixtures/sysv_cxx_local_covariant_nonleaf_rtti.csv)
reduce to [three comparisons per descriptor kind](../formal/fixtures/sysv_cxx_local_covariant_nonleaf_rtti_basis.csv).

The result's primary vtable can also be local. AbiCheck takes its
name and span from the verified symbol table, then follows the relocated
RTTI pointer in the live primary vtable. Strict L2 uses the verified
size and adjustment word from each release. A missing span or a size
change leaves the comparison incomplete. Snapshots preserve the local
sizes in an optional binary extension. The [four edits](../formal/fixtures/sysv_cxx_local_covariant_table_rtti.csv)
reduce to [three directional comparisons](../formal/fixtures/sysv_cxx_local_covariant_table_rtti_basis.csv).

A retained covariant thunk can establish that the call needs a virtual
result adjustment even when neither image has a matching result RTTI
anchor. Under the same verified public declaration, strict L2 marks the
comparison incomplete and asks for released-client replay. The native
case removes just the result RTTI symbol from each verified companion.
Both a compatible relink and an incompatible adjustment receive the same
incomplete diagnosis. The [four possible edits](../formal/fixtures/sysv_cxx_unanchored_covariant_result.csv)
reduce to [two witnesses for change versus compatibility](../formal/fixtures/sysv_cxx_unanchored_covariant_result_basis.csv).

If the thunk name is missing from both libraries, L2 can still identify a
bounded obligation. Both public declarations must establish the same
override of a direct public virtual base. The unchanged receiver vtable
must be exported, and the returned pointer must convert to a distinct
direct public virtual base of a non-final result. L2 then requests replay
of the released client. The declaration identifies the conversion. It
does not establish which adjustment word the hidden thunk uses. The
[four edits](../formal/fixtures/sysv_cxx_unnamed_covariant_thunk.csv)
reduce to [two client witnesses](../formal/fixtures/sysv_cxx_unnamed_covariant_thunk_basis.csv).
The frozen client sees both the adjusted non-null result and preserved
`nullptr`.

### Exceptions and cleanup across a shared-library replacement

The frozen caller executes a public entry point with a typed handler and a
fallback handler. A cleanup callback records whether it runs before the
throw, during unwinding, or never. The callback checks the active exception
count and the provider's token. The hidden matrix crosses both handler
outcomes with all three cleanup timings. Against the released provider
there are five changed observations and one compatible implementation
rewrite. The unchanged header lets the same executable observe the six
candidates and reuse those observations for all 36 ordered pairs. L0 leaves
the comparisons unconfirmed. L2 and the collected L4/L5 reports have no
findings against the released provider.

For a declared hierarchy, the thrown type has one direct exception base
that can be public, protected or private. All nine access transitions run
with exported RTTI and again with local RTTI. An existing typed handler
stops matching on the two transitions out of public access. The exported
descriptor exposes both losses at L0 and yields `BREAKING`. With local
RTTI, L2 reports the access narrowing with `API_BREAK`. A protected-to-private
transition also has that L2 verdict while the old handler continues to
use its fallback. The report's access operands distinguish these cases.

The nested rethrow fixture varies two choices independently. The provider
can rethrow the original exception or throw a new object of the same type
with a different payload. The inner destructor can run before propagation
or during unwinding. The frozen executable verifies that the outer
destructor runs second and during unwinding, then records the payload and
inner phase. GCC and Clang replay four providers, including a compatible
rewrite of the release. L0 leaves the replacements unconfirmed. L2 and the
collected L4/L5 reports give `NO_CHANGE` for all four replacements.

The exception ownership fixture runs a frozen client that keeps two
`std::exception_ptr` copies after catching the provider's exception. The
released contract destroys the object when the last client copy is dropped.
The generator independently retains a provider copy for selector 0 or 1.
The client checks that no destructor runs while its copies are live and
that exactly one destructor has run after the explicit `drain`. It records
whether the provider delayed destruction for each selector. The four
stripped providers include a compatible rewrite with identical headers.
The GCC and Clang replays use glibc and libstdc++ on x86-64. L0 is
unconfirmed, and L2 and the collected L4/L5 reports give `NO_CHANGE`.

The destruction-thread fixture moves the last client `std::exception_ptr`
to a worker, which rethrows and catches it before dropping ownership. The
released provider destroys the object on that drop. A replacement that
keeps a reference until the worker calls `drain` still satisfies the
thread-affinity promise. Keeping the reference until the main thread calls
`drain` after `join` changes the observed destructor thread. The client
records the thread and phase and requires exactly one destruction. Only the
thread affects compatibility in this contract. GCC and Clang use the same
public header in all three profiles. A linker export map limits the
provider to its declared API and the exception's ABI symbols. L0 is
unconfirmed, and L2 and the collected L4/L5 reports give `NO_CHANGE`.

The exception-unload fixture loads a provider with `dlopen` and captures
its exception in a frozen executable with no startup dependency on that
provider. After the original `dlclose`, `RTLD_NOLOAD` and the loaded program
headers independently check that the original mapping remains present. A provider
that keeps an extra handle and one that promotes itself to `RTLD_NODELETE`
both let the client safely destroy the exception. When the provider unloads,
the isolated client records the loss and exits with the exception still held.
The contract covers one load and close on Linux x86-64 glibc with libstdc++.
All builds use the same public header and export map. L0 is unconfirmed, and
L2 and the collected L4/L5 reports give `NO_CHANGE`.

The declared diamond fixture keeps `Raised : Left, Right`, with both
branches publicly inheriting `Failure`. The generator varies the two edge
virtuality bits independently. The old `catch (const Failure&)` matches
only when both paths share one virtual subobject. The replacement also
compares the base pointers reached through its own two branches, so the
old client does not use the replacement's object layout directly. L2
snapshots supply the two declared edges, and the live checker reports
which edges changed. The global ABI gate can report `BREAKING` even when
the handler's outcome is preserved. The L0 control and the released
handler-loss comparison both leave the result unconfirmed. CastXML supplies
both base edges even when unrelated function facts, such as `constexpr`,
leave the overall L2 assurance partial.

The access matrix keeps both paths virtual and varies whether each branch
inherits `Failure` publicly or with protected access. The provider-side
pointer comparison confirms one shared base in all four layouts. The old
typed handler matches as long as either path remains public. L2 reports
the precise narrowed edge, including when swapping the public path preserves
the handler. The ELF-only control and the handler-loss comparison both
remain unconfirmed.

The joint diamond matrix independently varies both access bits and both
virtuality bits. GCC and Clang build all 16 layouts, and the frozen client
and the two L2 frontends account for all 256 ordered transitions. The
handler matches when the virtual edges share a subobject and at least one
path is public. The nine selected live L2 comparisons cover every ordered
pair of the three runtime traces. They include a simultaneous access and
virtuality edit that changes the ABI report while preserving the handler's
fallback outcome.

```sh
python -m abiforge.run.sysv_cxx_exceptions /tmp/cxx-exceptions
python -m abiforge.run.sysv_cxx_exceptions --compact /tmp/cxx-exceptions-compact
python -m abiforge.run.sysv_cxx_exception_unload /tmp/cxx-exception-unload
python -m abiforge.run.sysv_cxx_exception_diamond /tmp/cxx-exception-diamond
python -m abiforge.run.sysv_cxx_exception_diamond --axis access /tmp/cxx-exception-diamond-access
python -m abiforge.run.sysv_cxx_exception_diamond --axis joint /tmp/cxx-exception-diamond-joint
python -m abiforge.run.sysv_cxx_exception_diamond --axis ranked-access /tmp/cxx-exception-diamond-private
python -m abiforge.run.sysv_cxx_exception_diamond --axis ranked-joint /tmp/cxx-exception-diamond-ranked-joint
python -m abiforge.run.sysv_cxx_exception_diamond --axis outer-access /tmp/cxx-exception-diamond-outer-access
python -m abiforge.run.sysv_cxx_exception_diamond --axis full-runtime /tmp/cxx-exception-diamond-full
```

[Lean](../formal/lean/AbiLean/SysvCxxExceptions.lean) proves the individual
enumerations. The first hidden matrix needs two observations even if the
schedule can also count handled exceptions. The declared base matrix needs one
typed-handler observation. For the 16 nested rethrow pairs, both recorded
values are needed to distinguish every change in the modeled contract. The
16 ownership pairs need one observation for each selector. For the nine
destruction-thread pairs, one observation of the destructor thread suffices.
The nine exception-unload pairs need one residency observation to classify
loss of the promise. The compatible fixture records a successful destructor
call separately. The 16 declared diamond pairs need both branch virtuality
facts to predict the three losses of the typed handler. The 16 virtual
diamond access pairs likewise need both access facts. For the
[joint matrix](../formal/lean/AbiLean/SysvCxxDiamondJoint.lean), Lean proves
that all four observations are necessary and that nine comparisons are the
minimum for the ordered runtime traces. The 72-comparison diagnostic schedule
also preserves the complete set of report kinds, symbols, old and new values,
and exact descriptions for this matrix. Lean proves minimality for this joint
observation. Each representative runs through the CLI with the stored L2
snapshots, and the nine live comparisons also extract L2 directly from the
providers. The receipt maps all 256 pairs to diagnostic representatives.

The [ranked-access matrix](../formal/lean/AbiLean/SysvCxxDiamondRankedAccess.lean)
keeps both edges virtual and independently uses `public`, `protected` or
`private` on each path. Both intermediate classes grant `Raised` friendship
for construction and destruction with private virtual bases. The typed handler
can match the shared base whenever one path stays public. The frozen client records 20 losses among the
81 ordered transitions. A `protected`-to-`private` edit reports an API break and
can preserve the handler trace. Lean proves that the two publicness bits suffice
to detect handler loss. Exact diagnostics also need the access ranks. The minimum
is four live comparisons for the directional traces and 26 stored comparisons
for the traces and diagnostics together.

The [ranked joint matrix](../formal/lean/AbiLean/SysvCxxDiamondRankedJoint.lean)
varies virtuality and all three access ranks independently on both lower edges.
It covers 36 layouts and 1296 ordered transitions, including 155 losses of the
old typed handler. Two virtuality bits and two publicness bits decide that loss
at L2. Nine live comparisons preserve the ordered runtime traces. The minimum
is 264 stored comparisons when retaining the trace, verdict and exact
diagnostics. Its outer edges remain public and non-virtual.

The [outer-access matrix](../formal/lean/AbiLean/SysvCxxDiamondOuterAccess.lean)
keeps the lower edges virtual, varies `public` and `protected` there, and varies
all three access specifiers independently on the non-virtual outer edges. A
typed catch needs an entirely public path to the shared base. Both frontends
check 36 profiles and 1296 directed edits, with 275 handler losses. Four live
comparisons preserve the directional traces. Lean proves the minimum of 117
stored comparisons for the traces and exact diagnostics, distinguishing
simultaneous narrowings on `Raised` by their base names.

The [full runtime matrix](../formal/lean/AbiLean/SysvCxxDiamondFullRuntime.lean)
varies all four access ranks and both lower virtualities independently while
keeping the outer edges non-virtual. Each compiler builds all 324 stripped
providers once and replays the same frozen client against each. This covers
104976 ordered trace pairs and 5219 handler losses through the product of the
observed provider classes. Lean proves that the six L2 edge bits suffice for
handler loss and that nine comparisons are minimal for the ordered runtime
traces. Both frontends compare the nine representative pairs with L2. An
additional comparison keeps the native trace while narrowing access and
reporting an API break with exact access diagnostics. Preserving every exact
diagnostic across the full matrix remains a separate obligation. Deeper
diamonds, virtual outer edges, chained rethrows, and concurrent unloading
remain open.

### Hidden C contracts with a frozen caller

Run on Linux x86-64 glibc with GCC and GNU binutils. Supply a fresh output
directory per frontend. The providers are stripped C17 shared objects built
with `-O2 -g0`. Each family links a client once against the old provider.
Every execution checks the same client digest. Each comparison runs through
both the live CLI and stored snapshots, with L2 present and L1 absent.

```sh
python -m abiforge.run.c_hidden_contracts /tmp/hidden-clang --backend clang
python -m abiforge.run.c_hidden_contracts /tmp/hidden-castxml --backend castxml
```

Each family keeps one promise that its prototype does not state. Keys 0 and 1
can break it independently. Both old calls return 17.

| Family | Promise | What the frozen client checks |
| --- | --- | --- |
| `payload` | Which word of a `const void *` is read | The returned word |
| `variadic` | The class of the unnamed argument | XMM0 against ESI, through a SysV machine caller |
| `callback` | The callback runs exactly once | A sum in its own context |
| `capacity` | At most `capacity` bytes are written | The byte after the buffer |
| `ownership` | The argument is borrowed | Its own `free` interposes the library's |
| `nullable` | Null selects a default | The returned default |
| `error` | A failure is negative | The sign of the result |
| `sized` | The first, 8-byte request version is still served | The returned field |
| `alignment` | The element's natural alignment is enough | A pointer 4 bytes past a 16-byte boundary |
| `lifecycle` | A closed session can be opened again | A use after close and open |

The table applies separately to each family.

| Replacement | Key 0 | Key 1 | L2 verdict | Old client contract |
| --- | ---: | ---: | --- | --- |
| Different code, same protocol | 17 | 17 | NO_CHANGE | Preserved |
| Only key 0 changes | 29 | 17 | NO_CHANGE | Broken |
| Only key 1 changes | 17 | 29 | NO_CHANGE | Broken |
| Both change | 29 | 29 | NO_CHANGE | Broken |
| Export renamed | Missing symbol | Missing symbol | BREAKING | Broken |

The last row requires the loader diagnostic for `entry`. Status 127 alone
is ambiguous. For an ellipsis or a `void *` the assurance note names the
unverified protocol. Neither the note nor a changed instruction sequence
establishes a break. The other seven families have an ordinary typed
prototype, so abicheck reports `NO_CHANGE` with no note. `summary.json` lists
them as `undisclosed`. Only a client run finds such a break.

In `summary.json`, `rows` contains the 100 observations and `proof` compares
four schedules per family against the [Lean model](../formal/lean/AbiLean/HiddenContracts.lean).
The bridge groups replacements by the same public prototype, exported name
and selected client results. If the full client outcomes in a group disagree
on compatibility, the answer is `unknown`. One observed failure is decisive.
Both selectors are necessary to certify the compatible rewrite. These labels
apply to the specified clients and remain separate from the static exit code.
The Lean model also proves that a session of `m` calls decides every change
confined to the first `n` calls exactly when `m` is at least `n`.
The two frontends repeat the same 50 replacement scenarios. Keep them outside
the primary L2 inventory.

### Selector classes of real C protocols

The two families above have two hand-picked selectors. `fcntl`, `setsockopt`
and `prctl` have dozens, and running all of them against every replacement is
wasteful when several share a decoder. `model/c_protocols.py` records the
documented contract of each selector with its source: argument kind, payload
type, fields read and written, and the decoder it shares with others.
`model/c_protocol_classes.py` derives the classes from these facts before any
build. Each protocol also states its argument passing rule, the admitted edits
and what L2 can observe. These statements are never used to derive classes.

An *atom* is one contract fact that a provider can change independently, for
example the position of `flock.l_pid` or the single `va_arg` in glibc's
`fcntl`. A selector depends on a set of atoms. Selectors belong to one class
exactly when these sets are equal. Sizes, registers, C types and test results
never merge selectors. A selector without one usable contract is `unknown`,
gets no class and stays outside every claim.

```sh
python -m abiforge.model.c_protocol_classes            # minimum schedules
python -m abiforge.model.c_protocol_classes --verify   # compare with Lean
python -m abiforge.run.c_protocol_contracts /tmp/protocols --backend clang
python -I research/standard-space/protocol-classes/verify.py \
  /tmp/protocols/summary.json --backend clang
```

The replay links one client per protocol against the old library and runs the
same file on stripped GCC providers (`-O2 -g0`) that forward to the real libc
call. As the reference it builds every set of atoms and runs every selector.
Two reduced runs use separate builds and only the scheduled selectors:

* the observation schedule runs on the old library and one library per atom.
  The reconstruction must match all cells of the reference;
* the detection schedule runs on the old library, a compatible rewrite, one
  library per atom and the library with all atoms changed. It must flag
  exactly the libraries that break a call in the reference.

The verifier reads only `summary.json` and the Lean export in
`formal/fixtures`, and uses no ABIForge code. It recomputes the classes from
the recorded matrix, rejects every smaller selector set, and checks both
reduced runs, the pinned inventory, the controls and the exact findings, exit
codes and scope notes of the checker runs.

| | `fcntl` | `setsockopt` | `prctl` |
| --- | ---: | ---: | ---: |
| Selectors (plus unknown) | 27 (+2) | 33 (+4) | 15 (+2) |
| Classes | 7 | 6 | 6 |
| Minimum to know every selector's outcome | 6 | 6 | 5 |
| Minimum to notice any break | 4 | 6 | 4 |
| Reference builds / client calls | 1024 / 27648 | 256 / 8448 | 32 / 480 |
| Observation run, builds / client calls | 11 / 66 | 9 / 54 | 6 / 30 |
| Detection run, builds / client calls | 13 / 52 | 11 / 66 | 8 / 32 |
| Checker comparisons, all tested and reduced | 32 / 8 | 28 / 8 | 22 / 8 |

The two minima answer different questions. `F_GETLK` depends on everything
`F_SETLK` depends on, so it notices each of its breaks, but it cannot tell
whether `F_SETLK` itself broke. Dependent classes make the class count larger
than the detection minimum.

The checker compares the kept replacements, stored and live, not every set of
atoms. A second, separate pass compares one representative per public
projection (header text and dynamic exports) on both routes. Its answer must
equal the full answer of every member of that projection.

Three results limit the claim.

* When each handler can change independently, no reduction exists. The
  `per_selector` model needs all 75 selectors, and 75 builds with one changed
  handler each broke exactly that selector.
* Plausible groupings are wrong. `SO_LINGER` and `TCP_CONGESTION` are both
  option 13. `F_SETOWN_EX` and `F_SET_RW_HINT` both pass a pointer to eight
  bytes in RDX. `PR_GET_PDEATHSIG` and `PR_GET_TSC` both take `int *`. One
  measured change separates each pair.
* The `rogue` control changes the handler of one selector outside the
  schedules. The full run sees the break and the reduced schedules miss it.
  The summary records it as a violation of the model, not as coverage.

The providers are written to share decoders exactly as the model declares.
Agreement therefore tests masking between simultaneous changes, the minima and
the client as an oracle. It says nothing about the decoders of a library that
ABIForge did not write. The [Lean proofs](../formal/README.md#selector-classes-of-documented-c-protocols)
have the same scope. At L2 every hidden edit still yields `NO_CHANGE` with a
scope note, recorded as an insufficient observation and never as proven
compatibility.

### C ABI at L2 on Linux x86-64

Run the main matrix with Clang and CastXML and the GCC-specific cases with the native GCC frontend.

```sh
python -m abiforge.run.c_abi_l2 /tmp/c-abi-clang --frontend clang
python -m abiforge.run.c_abi_l2 /tmp/c-abi-castxml --frontend castxml
python -m abiforge.run.c_abi_l2 /tmp/c-abi-gcc --frontend gcc
```

Use `--family` to select individual families. The campaign runs on native
glibc Linux x86-64 with little-endian SysV LP64 and needs Clang, a C++ compiler, a
cgo-enabled Go toolchain, GNU Fortran, rustc, cbindgen, GNU readelf and the selected header
frontend. The native GCC cases require a matching compiler and header plugin. The matrix writes
generated sources, stripped libraries, frozen C11 and C23 clients, snapshots, live
and stored comparison reports, and a checked `receipt.json`. The receipt
requires the ELF architecture and the header target, pointer width, and
endianness to agree. It records the native glibc version. CI publishes the
receipts and the stored and live JSON reports, including separate comparisons
for the public dependency providers. The digest index verifies the compiler
frontend, target, evidence level and operand type from each report's own
provenance. It checks the independent witness, expected verdict, exit code
and findings for every frontend and family pair and lists the open target
obligations.

| C-facing contract | Change and independent witness | Compatible control |
| --- | --- | --- |
| C library that exports a callback pointer as data | The frozen caller emits a SysV indirect call and the new provider defines a Win64 callee in LLVM IR. L2 must report `var_type_changed` on the exported object. | An implementation-only edit and an explicit spelling of the default SysV convention both preserve the frozen result and produce an empty ABI diff. |
| C record with bit-fields | Swapping equal-width bit-fields preserves the record size and changes the old client's result from 17 to 29. Separate probes cross a zero-width barrier and move a packed field across a 32-bit allocation-unit boundary. L2 must report `type_field_offset_changed`. | Rewriting only the getter preserves the frozen result. |
| C++ library that exposes a C record from a dependency | Swapping equally sized fields changes the old client's result from 17 to 29. L2 must report `type_field_offset_changed` on the public record. The dependency ledger must include both ELF edges and their resolved imports. Separate provider L2 comparisons check both `libcodec.so` and `libbias.so` against their own headers. The frozen client also replays the replacement with the original bridge still installed. | A private C++ layout change preserves the C result and produces an empty ABI diff. |
| Go c-shared library with a C facade | The argument grows from `int` to `long long`. The C compiler checks the facade against the cgo-generated header, and the frozen C client observes the mismatch. L2 must report `func_params_changed` on the C export. | A private Go layout change preserves the frozen result. A linker export list gives the DSO the same public symbol boundary as the facade. |
| Fortran `BIND(C)` library | A frozen C client observes reordered public record fields through the header generated by gfortran. L2 reports the field offset change. | A private Fortran layout edit preserves the generated declarations and the client result. |
| Fortran assumed-shape C descriptor | Native GNU Fortran lowering distinguishes a pointer to a standardized C descriptor from a raw array pointer. The fixture corrects the emitted prototype when it uses the same declaration for both and passes a non-contiguous view through the compiled interface. | Equivalent Fortran implementations keep the descriptor prototype and its result. |
| Rust cdylib with a cbindgen header | A frozen C client observes reordered fields in a same-size repr(C) record. L2 reports the field offset change. | Changing the size of the private Rust type leaves its opaque C declaration and client behavior stable. |
| C bridge with an absent retained DT_NEEDED target | A frozen client fails to start when the candidate search cannot resolve the library that the old search provided. L2 reports `runtime_needed_unresolved`. | The retained dependency stays available and the client starts. |
| C library with a private TLS slot | GNU readelf reports an initial-exec relocation and glibc refuses the late load. L2 reports `static_tls_introduced`. | Both dynamic models preserve the separate TLS values for two threads. |
| C bridge with a retained unversioned import | Removing the leaf symbol while keeping the bridge and intermediate unchanged makes the frozen client fail to resolve the import. Adding the symbol to a DSO searched earlier changes the observed result and reports `runtime_symbol_provider_changed`. | Adding an unrelated leaf export preserves the binding. |
| C bridge with a retained weak unversioned import | The frozen C client takes its fallback path when the old provider stops exporting the optional symbol. L2 reports `runtime_weak_resolution_changed` after verifying both dependency closures. | A retained weak provider preserves the binding and client result. |
| C bridge with a versioned transitive import | With both the bridge and its intermediate DSO frozen, removing `BIAS_1` from the leaf provider stops the glibc loader. Removing the versioned symbol while retaining its version node also prevents the old call. The matrix separately checks a provider symlink with a different SONAME and a weak import in an intermediate without section headers. `--follow-deps` reports `imported_symbol_unprovided` for the affected import. | Adding a new default and retaining `BIAS_1` still works. A provider with no version metadata also permits the old call, with a loader warning. |
| C bridge with a versioned interposed import | The glibc relocation trace identifies the actual provider of a retained import. An earlier definition can change the client result. Glibc still validates the named dependency's mandatory version node, and an unresolved weak import can take a valid C fallback. | An earlier provider exporting a different version leaves the original binding and client result intact. |

| Native C mechanism | Independent observation |
| --- | --- |
| Integer, complex, extended floating point, bit-precise integer and vector returns | LLVM return lowering and provider-side size |
| C23 bit-precise integer calls across the SysV eightbyte boundaries | LLVM distinguishes one integer register, two integer registers, and an indirect argument with a hidden return buffer. A separate fixture keeps size and alignment fixed and the frozen client observes a changed sign bit. Constant expressions for the same width compare equal. |
| IEEE binary16 and equal-size extended floating-point formats | LLVM shows the half-precision result in a vector register and the two-byte integer result in a general-purpose register. The compiler and old client distinguish x87 and binary128 stored array elements. Equal-size by-value aggregates have independent argument and result lowering witnesses. |
| Variadic prototypes, by-value aggregates and hidden return buffers | LLVM fixed versus variadic prototypes, indirect parameters and `sret`. A variadic reader checks general-purpose and SSE register-save offsets and values spanning both register save and stack overflow areas. |
| Old-style definitions and default argument promotions | LLVM entry type changes from promoted `double` to prototype `float` |
| C callbacks in parameters, return types and flexible arrays | LLVM distinguishes integer and floating-point arguments. Function-to-pointer adjustment and an equivalent GNU zero bound serve as controls. Renaming a flexible callback tail does not hide a changed element signature. |
| C23 fixed enum types and expression-based `typeof` and `typeof_unqual` returns | Explicit enum size and LLVM return lowering. An unchanged operand expression whose underlying type changes is paired with a direct, equivalent type spelling. |
| Same-size aggregate classification and integer register exhaustion | Clang lowering of INTEGER/SSE versus INTEGER/INTEGER argument and return values. With five prior integer arguments, the latter aggregate goes to memory. |
| SSE exhaustion and mixed stack alignment | Eight doubles exhaust the SSE bank. A two-word pair spills intact and the trailing integer uses R9. A frozen assembly caller checks both scalar orders around a packet whose alignment changes from 32 to 64 bytes, with and without a hidden result. |
| [Packing and vector calls](CLANG_CALLS.md#packing-sysv-and-ms_abi-on-linux-amd64) | LLVM IR and assembly check SysV wrapper arguments and results, the last available vector register after a packed record, and the number of indirect parts for raw Microsoft ABI vectors. |
| Mixed INTEGER/SSE register allocation | The compiler places the next wide argument in YMM7 when a mixed aggregate rolls back both register allocations. A hidden result pointer can exhaust the integer registers and trigger the same rollback. X87 stack arguments leave the vector register bank available. |
| GNU transparent unions and compiler-specific C calling conventions | LLVM identifies a packed union argument reassigned from registers to memory. A separate union keeps the same transport. Frozen register observations cover Clang's regcall, preserve_most and preserve_all, plus native GCC's translation-unit ABI selection and a declaration that explicitly selects SysV. |
| Variadic enum promotion and wide vector overflow | A variadic reader observes the width of a fixed-underlying-type enum after the default argument promotions. Compiler output independently verifies alignment for 32-byte and 64-byte vectors passed on the overflow stack. |
| Dynamic TLS relocation and exported symbol kind | GNU readelf distinguishes the TLS descriptor and traditional dynamic TLS relocations. Glibc preserves distinct thread values across the descriptor transition. Replacing an exported TLS symbol with an ordinary object makes the client observe shared storage and L2 reports `symbol_type_changed`. |
| Packed records, unions, enum representation, flexible arrays and flexible matrices | Compiler-measured field offset, aggregate size, enum width and element stride |
| Anonymous aggregates, VLA parameters and bit-field allocation | Frozen clients observe promoted field offsets, variable-length row strides and the signedness of an unchanged-size GCC bit-field. A separate compiler-option transition exercises Microsoft bit-field allocation on Linux. |
| `-fpack-struct=1` and `-fshort-enums` with identical public headers | A frozen client observes the field offset after packing. Clang reports an eight-bit enum return and the runtime witness measures the enum width. The four packing and short-enum combinations measure both enum width and record offset. ABI-equivalent explicit options serve as controls. |
| `-funsigned-char` with identical public headers | LLVM records the changed extension of a plain `char` parameter or return value. A frozen client observes the provider interpret the sign bit differently. Both frontends report `char_signedness_changed` as `COMPATIBLE_WITH_RISK`. The default and explicit signed options compare cleanly. Explicit `signed char` and `unsigned char` preserve their lowering and runtime result under the flag change. |
| Linux x86-64 extended floating-point calls | LLVM distinguishes x87, binary64 and IEEE binary128 parameters and returns. The option transitions preserve the public header, and a typedef retype holds size and alignment at 16 bytes. Explicit x87 is equivalent to the default. |
| Linux x86-64 complex long double calls | Identical headers and native layout assertions accompany LLVM signatures that distinguish x87 pairs, scalar double pairs, and a binary128 hidden result buffer. A frozen C client exercises the provider through a stable witness and explicit x87 compares equal to the default. |
| Plain `char` exposed through typedef chains, exported data and public records | A frozen client passes a typedef value, writes a DSO's exported object, or passes a record with its high bit set. The provider's LLVM IR shows the changed sign interpretation and L2 reports the risk. A record outside the public C surface leaves the comparison clean. |
| Array parameters, pointer-to-array returns, exported arrays, atomic qualifiers and TLS objects | Array index stride and object extent, equivalent adjusted parameters, declared object alignment, atomic LLVM load, and TLS object size |
| ELF version nodes, export visibility, weak binding and IFUNC | The old client is rejected by the loader for the removed version or hidden export. A resolver returning the same C implementation preserves the client result. Changing the sole function provider to weak preserves the call and produces a binding finding. |
| Default ELF versions and TLS alignment | A frozen versioned relocation stays bound to its original alias while dlsym follows the new default. Removing the old alias fails even when its version node survives. GNU readelf and glibc dlsym independently measure exported TLS alignment. |

Pass each side's shipped headers to L2, including dependency headers that
define types the public contract promises. Preserve the consumer target,
language mode, include search order and ABI-affecting defines/options with
the snapshot. `--follow-deps` separately follows loader edges and checks
import resolution. For compiler-option transitions, the campaign compares two
saved snapshots and replays each operand live against the other snapshot.
This preserves each side's flags because the inline CLI compile context
applies to the invocation. Comparing every dependency member's ABI requires its own
headers and binaries or a release comparison that includes those members.
The default header scope retains directly referenced system types.
Use `--include-system-declarations` symmetrically when deep changes in
system-header declarations are part of the contract being measured.

The matrix covers the listed mechanisms for Linux SysV AMD64. Other Linux
targets, ILP32, big-endian variants, musl and additional compiler-specific
ABI modes require their own profiles. The [C ABI inventory](model/c_abi_l2_inventory.py)
maps generator families to C, SysV AMD64 and ELF obligations and lists the
subcases still open. The integration test checks the mapping and requires every
selected family to run in CI, including the Go provider.

Completeness has two separate obligations. Generation is complete when every
case of a stated domain has a representative and the generator emits only
cases in that domain. Verification is complete when the chosen evidence
distinguishes every supported incompatible pair from compatible pairs.
[Function parameter edits](../formal/FUNC_FRAGMENT.md) and
[return edits](../formal/RET_FRAGMENT.md) have Lean enumeration proofs and
independent SysV call witnesses for finite domains. The family inventory
records executable evidence for broader mechanisms.

[Lean's hidden-contract model](../formal/lean/AbiLean/HiddenContracts.lean)
shows why a public prototype and export can be insufficient. The variadic
fixture above keeps `int entry(unsigned key, ...)` and changes the unnamed
argument from `double` to `int`. The L2 comparison yields the same verdict
and scope note as the compatible control. Clang source replay detects the
direct type change, and the frozen SysV caller distinguishes the outcomes.
A complete claim for a fragment must state its input domain,
compatibility predicate and available evidence together.

The `typeof` witnesses
cover scalar type operands and expressions in direct returns, parameters,
fields and exported objects. The matrix also checks typedef chains and
nested pointer declarators in returns, parameters and exported objects.
The suite resolves expression-derived pointers to fixed arrays in returns,
including equivalent direct spelling and a change to the array stride. Defined
function-pointer results get a separate check for equivalent C23 spelling and
the callback calling convention. The named field probes cover file-scope
structs and unions. They skip anonymous fields and bit-fields.
Header evidence uses the declarations and compile options supplied to the
scan. It cannot establish that a foreign-language
implementation matches stale headers, that an opaque handle obeys its
ownership contract, or that a runtime plugin loaded by name remains
compatible. Those cases need producer evidence or an independent client.

#### C boundary witnesses at L2

The C inventory contains 207 families and 420 comparisons per Clang and
CastXML frontend. Their expected outcomes are 209 unchanged controls,
184 ABI breaks, two source breaks, 22 risks and three compatible changes per frontend.
The native GCC profile adds 12 families with 12 unchanged controls and 11
breaking comparisons. These counts measure the selected C cases. Running
two frontends on one case checks agreement on that case.

The CI inventory links each question to its `boundary_witnesses` and the
corresponding family receipts. A control must have an empty diff. A change
must have the expected verdict, exit code and findings on the named entities.
The following observations come from the compiler, the producer or the
loader independently of the checker.

| Boundary | Observation |
| --- | --- |
| Unsigned bit-fields | Read 7/8, 15/16 and 31/32 bits through byte, short and word results. Check all three LLVM definitions. |
| C23 variadic spills | Exhaust six integer and eight SSE slots. Supply a 64- or 65-bit integer both before and after the ellipsis, followed by a double. |
| Extended complex elements | Switch between x87 and binary128 with a fixed 80-byte record and a callback array. Check the element representation and arithmetic in LLVM. |
| Vector union | Overlay a 256-bit vector with integer and double arrays. AVX changes the SysV argument. The two Microsoft ABI functions retain indirect argument and hidden result pointers. |
| C23 pointer expressions | Match direct spellings of array and callback pointers in a parameter, public object and field. Change the extent or callback argument and require all three findings. |
| Qualified pointers and VLA stride | Follow a qualified field through two pointers. Separately observe 7 and 9 elements for two compound bounds at the same inputs. |
| GCC atomic storage | Assert exact sizes 3, 5, 7, 9, 15 and 17 and byte alignment for atomic byte records. Move the first field from offset 1 to 8 in a fixed 64-byte envelope. |
| Call and source compatibility | Replay five original machine calls. Compile each original typed assignment separately against all three headers. |
| Variadic promotions | Compile an old-style callback separately. Verify double promotion and the switch to a float prototype in the indirect call. |
| Object alignment | Keep a single vector and a two-dimensional array at fixed sizes. Reduce each alignment from 64 to 32 and compare equivalent attribute spellings. |
| Mixed symbol kinds | Keep the importer and fallback function fixed. A visible object shadows the function. Compare addresses without calling the object. |
| Dependency scope and TLS | Compare an IFUNC address in the default scope with a direct provider lookup. Resolve both versions of a weak TLS alias in two threads after removing section headers. |
| Generated C contract | Compile the facade with the cgo-generated header and reject a stale pointer prototype. A frozen client sees 17 become 29 when two same-size fields change order. |

The five signature edits remove a trailing integer or an intervening SSE
argument, change a word argument or result between integer and pointer,
or add a previously ignored result. The `preserved_signature_edits` receipt
records the real per-symbol verdicts in `signature_verdicts`. It requires
each old typed assignment to fail, the original machine client to pass,
both comparisons to return `API_BREAK` and every affected finding to
contribute exit 2. A second frozen client calls the edited function after
the removal of a trailing argument.

The inventory's `target_profile_complete` flag describes the listed
obligations after a complete receipt check. It gives no percentage for
all C programs or other platforms. The [C coverage plan](../docs/contribute/plans/abiforge-c-language-basis.md)
separates compiler, loader, evidence and source-client coverage.

#### Compositional SysV named-argument placement

The [allocator model](../formal/lean/AbiLean/SysvCallAllocation.lean) takes
already-classified INTEGER and SSE scalars, every two-eightbyte INTEGER/SSE
combination, and a three-eightbyte MEMORY argument. Stack arguments occupy
eight-byte slots. Lean proves atomic rollback, composition over arbitrary
finite argument lists, and translation by a symbolic stack cursor. All 63
register-bank states are reachable and necessary to preserve exact locations
at a fixed cursor. The [441 zero-cursor transitions](../formal/fixtures/sysv_call_allocation.csv)
and six longer or edited sequences are checked with GCC and Clang callers in
C17 and C++17. An assembly entry captures the incoming registers and stack.

After six integer arguments the mixed aggregate spills and the following
double uses XMM0. Retyping the aggregate to two SSE eightbytes uses XMM0 and
XMM1, moving that same double to XMM2. L2 reports the changed argument classes,
and the implementation-only relink compares cleanly. ELF-only evidence gives
the same result for both replacements.

The [recursive classifier](../formal/lean/AbiLean/SysvAggregateClassification.lean)
connects natural C/C++ arrays and nonempty records of ordinary integer,
`float`, and `double` leaves to the allocator. It uses the recursively padded
size and the positions of scalar leaves. INTEGER dominates SSE within an
eightbyte. Larger objects use MEMORY and advance the symbolic stack cursor
by their actual rounded size. Array parameters must already have undergone
the language's parameter adjustment. The transport proof uses ordinary
alignment of at most eight bytes. Over-aligned objects, bit-fields,
inheritance, nontrivial C++ members, SSEUP, x87, and variadic metadata require
additional rules.

Natural unions in this fragment overlay their alternatives at zero, take
the maximum alignment, and round the maximum alternative size to that
alignment. Lean proves that lane classification folds over every declared
alternative and is invariant under swapping adjacent first alternatives.
Eight argument transport representatives are necessary and sufficient for
the 12 [union fixtures](../formal/fixtures/sysv_union_aggregate_classification.csv).
Seven return representatives realize all routes of the recursive model.
MEMORY argument size remains symbolic because different sizes move the
next stack position by different amounts. GCC and Clang observe all 27
active-member choices per language, with 135 argument captures at five
pressure settings and 27 return captures in both C17 and C++17. Retyping
one inactive alternative from `double` to `unsigned long` keeps the union
size and alignment and moves the parameter from SSE to INTEGER. Clang and
CastXML report the field and parameter changes at L2. The frozen client
observes 11 on the released provider, 23 on the replacement and 11 on
the compatible relink. Packed unions and alternatives with vector, x87,
bit-field or nontrivial C++ semantics are outside this certificate.

The [default bit-field model](../formal/lean/AbiLean/SysvBitFieldTransport.lean)
covers flat natural records with ordinary scalars, named unsigned bit-fields
and unnamed zero-width separators. Lean proves that field placement depends
on the bit position modulo 64 and a whole-eightbyte translation, and that
each nonempty field stays within an eightbyte. A zero-width declaration
aligns the next position without contributing a register class. The 11
[layouts](../formal/fixtures/sysv_bit_field_transport.csv) have a minimum
of eight representatives for argument transport and seven for result routes.
GCC and Clang independently
check the emitted bit masks, 55 argument placements and 11 result placements
in each of C17 and C++17. L2 reports a width increase from 7 to 8 bits and
the one-bit shift it causes in the next field, with the same size, alignment
and argument carrier. The released C caller returns 22, 11 and 22 against
the old, changed and compatible providers.

The [nested model](../formal/lean/AbiLean/SysvNestedBitFields.lean) composes
bit positions through natural structs and arrays of those structs. Child
layout uses its padded extent for both array stride and the next sibling.
Lean proves that offsets add across nesting levels and that equal child
size, alignment and register class in isolation can lead to different
registers in a parent. Placing a child containing a `float` and an unsigned
bit-field after a four-byte prefix yields INTEGER/INTEGER or INTEGER/SSE,
depending on the child's field order. Both L2 frontends report the two
field offsets and the parent parameter's change. The old executable returns
13, 23 and 13 across the old, changed and compatible providers. Recompiling
it against the changed provider returns 13.

The 11 nested layouts have eight minimum argument representatives and
seven minimum result representatives. The compact replay runs 40 argument
captures and seven results instead of 55 and 11. The full replay still
checks the layout and bit masks of all 11 fixtures.

The [GNU full-record packed model](../formal/lean/AbiLean/SysvPackedBitFields.lean)
covers flat records of named unsigned bit-fields, ordinary scalars and
zero-width separators. Lean proves that a named field spanning two
eightbytes contributes INTEGER to both, that a zero-width field retains
its base alignment as a separator, and that a misaligned ordinary scalar
forces a stack argument. The 13
[layouts](../formal/fixtures/sysv_packed_bit_fields.csv) have ten minimum
argument representatives and seven minimum result representatives. GCC
and Clang check the bytes, 65 argument placements and 13 result
placements per language. The compact replay checks 50 argument placements
and seven results.

Changing a packed field from 33 to 31 bits moves the following float from
bit 40 to bit 32 while keeping size 16 and alignment one. Both L2
frontends report the width, float offset, and parameter transition from
MEMORY to INTEGER/INTEGER. The released client returns 13, 23 and 13
against the old, changed and compatible providers. The recompiled client
returns 13 against the changed provider.

The [unnamed bit-field matrix](../formal/lean/AbiLean/SysvUnnamedBitFields.lean)
fixes a float at offset zero and varies the width of a trailing unnamed
`unsigned long` field through 0, 8 and 32 bits. Size eight and alignment four
agree on both compilers. GCC 14.2 and Clang 19.1.7 use the same SSE argument
and return routes at width zero. At widths 8 and 32, GCC uses INTEGER and
Clang uses SSE. Lean proves that widths 0 and 8 are necessary and
sufficient to represent the observed compiler pairs in this domain.
Assembly probes independently verify both directions of transport in C17
and C++17. A frozen client returns 13 on the released library and its
same-compiler relink. After changing compiler it returns 23 at width 8
and 13 at width zero, with the same header. Both L2 frontends give
`NO_CHANGE` in those comparisons. The measured transport is
compiler-version evidence for these declarations.

The [named signed bit-field model](../formal/lean/AbiLean/SysvSignedBitFields.lean)
covers a single `int` bit-field at offset zero with widths 1, 5, 16 and
32. Signed and unsigned declarations have identical size, alignment and
INTEGER transport. Lean proves that the top bit alone determines whether
the decoded values differ, and that two probes suffice to distinguish
those value outcomes. Native tests use separate translation units and
assembly register probes for 11 bit patterns, in C17 and C++17.
GCC/CastXML and Clang both report the declared field type change at L2.
The frozen five-bit client always decodes its low payload as 3 and
receives results 31, 63 and 31 on the original, unsigned and compatible
providers for its all-ones payload. The results encode the decoded
payload plus 32. Other signed bit-field base types and packed nesting
remain separate obligations.

The [union bit-field model](../formal/lean/AbiLean/SysvUnionBitFields.lean)
holds a `double` at offset zero and varies an `unsigned long` alternative.
Size and alignment stay at eight. An added named bit-field contributes
INTEGER even when the caller uses only the `double` member. Both L2
frontends report the new member and the change from SSE to INTEGER. With
an unnamed zero-width alternative GCC 14.2 uses INTEGER and Clang
19.1.7 uses SSE. The header is identical and both L2 frontends report
`NO_CHANGE`. Frozen clients observe the cross-compiler break in both
directions and accept the same-compiler relink. Lean proves three
minimum representatives for these compiler pairs. Native C17 and C++17
probes check arguments and results with no bit-field and with widths 0,
1, 5, 32 and 64. Other union member combinations and packed unions
require separate evidence.

Two eight-byte children whose float and integer are in opposite orders both
pass as INTEGER by themselves. Placing either child after a four-byte integer
in a parent can give INTEGER/INTEGER or INTEGER/SSE. The classifier therefore
carries positioned leaves across that boundary. Lean certifies eight transport
representatives for the 13 fixture layouts. Native checks exercise every
layout at five pressure settings in GCC and Clang for C17 and C++17. A nested
leaf edit also has a separate L2 comparison and frozen-client control.

For GNU full-record `packed`, the model places each member at effective
alignment one and checks the natural alignment of scalar leaves at their
absolute offsets. Two nine-byte records with declared alignment one can
therefore differ in transport. Lean proves a minimum of five transport
representatives for the eight admitted layouts. GCC and Clang check all
eight at five pressure settings in C17 and C++17. L2 finds the field-offset
change on the by-value exported function when packing its declaration. A
frozen client accepts the implementation-only relink and detects the
incompatible replacement. L0 sees the same symbol ABI for both replacements.

A separate probe records the compiler version and argument route for an array
of two packed records with a five-byte element stride. When the first
`float` sits at byte 4 and the second at byte 9, GCC 14.2 passes the
aggregate in two GP registers while Clang 19.1.7 passes it in memory.
Both agree on the layout. This case requires compiler-specific transport
evidence and is outside the common transport certificate. Other packing
directives and explicit alignment attributes also require separate rules.

The [explicit record alignment model](../formal/lean/AbiLean/SysvOveralignedRecords.lean)
fixes two scalar records at 64 bytes each and varies their alignment
independently across 16, 32 and 64 bytes. Lean proves minimum coverage of
the relative stack trace for the two declared alignments with 54
representatives out of 72 phase fixtures. The phase proof applies to any
count of earlier spilled integers. GCC and Clang check the stack base,
all record words, and the trailing integer and floating arguments for
ordinary returns and hidden result pointers in C17 and C++17. The
compact replay runs the 54 cases in each call form. Changing the
alignment from 32 to 64 bytes keeps the record size but shifts the
argument location. Both L2 frontends report the alignment change, and
the frozen client returns 17, 29 and 17 against the old, changed and
compatible providers in each return mode.

The [aligned result model](../formal/lean/AbiLean/SysvAlignedResults.lean)
keeps a 64-byte return value in caller-provided storage and varies its
alignment across 16, 32 and 64. Lean proves that a replacement accepts
all originally valid buffers if and only if its required alignment
does not increase. The 21 alignment-pair and address cases reduce to
12 representatives. Native C17 and C++17 callers and providers test the
hidden pointer in RDI, the returned address in RAX, and the placement of
a following integer and floating argument. L2 reports the change from
16 to 64 bytes at fixed size. The frozen client supplies a 16-byte
aligned address with remainder 16 modulo 64. The original and
compatible providers accept it, and the replacement reports the
alignment mismatch. A caller rebuilt against the replacement supplies
64-byte aligned storage.

The [flexible row model](../formal/lean/AbiLean/SysvFlexibleRows.lean)
keeps an eight-byte header and an inline flexible array of rows of
four-byte elements. Lean proves that a width change preserves row zero
and moves every later row at a column common to both versions. The full
matrix covers widths 2, 3, 4 and 8, three row indices and two common
columns. Its 28 minimum representatives preserve the ordered width pair
and the address-equality decision across the 96 cases. GCC and Clang
independently read the bytes and measure the offsets in C17 and GNU
C++17. Both L2 frontends report the change from `[][2]` to `[][4]`
despite the same header size and tail start. The frozen C caller observes
17, 29 and 17 at its later-row access across the original, incompatible
and compatible providers. The first row and the rebuilt caller preserve
their result.

The [flexible callback model](../formal/lean/AbiLean/SysvFlexibleCallbacks.lean)
keeps the same eight-byte record prefix and pointer slots. It varies
the first callback argument and the result between `unsigned long` and
`double`. Lean proves the argument and result changes are independent,
and four representatives cover the change decisions for all 16
ordered signature pairs. GCC and Clang exercise the four typed calls
in C17 and GNU C++17. An assembly callback captures the integer and
SSE arguments and returns distinct values in RAX and XMM0. Frozen
callers distinguish changes to the argument, result or both and
accept an implementation-only relink. Both L2 frontends identify
the declared callback type change at the unchanged array slot.

The ordinary return model has seven transport routes. Six use the separate
INTEGER (`RAX`, `RDX`) and SSE (`XMM0`, `XMM1`) result banks. A MEMORY
result takes a caller-owned destination in `RDI` and returns that address in
`RAX`. Lean proves the hidden input composes with any finite sequence of
named arguments just like a leading INTEGER argument. It also proves that
the seven return routes require seven representatives. This minimum is for
transport and the associated argument shift. Payload layout and diagnostics
are checked separately.

An assembly caller checks all 22 layouts with GCC and Clang in C17 and
C++17. It observes the result registers or buffer and checks the visible
sixth integer argument and the first SSE argument under both conventions.
Changing a packed result to its natural layout keeps ELF symbol resolution
intact. The replacement stops filling the frozen caller's result buffer.
L2 reports the field offset on the exposed return type. The
implementation-only relink preserves the frozen call and compares cleanly.

### Default x87 operands and results

The [x87 transport model](../formal/lean/AbiLean/SysvX87Transport.lean) covers
default LP64 `long double`, a singleton record wrapping it, GNU complex
`long double`, and a naturally aligned tagged record. Named arguments use
memory aligned to 16 bytes. The tests exercise an even stack cursor and
an odd cursor after a spill. Lean proves translation by any even number
of eightbytes over arbitrary finite lists of ordinary and x87 arguments.
Six representatives are necessary and sufficient for the observed input
coordinates and return routes of the eight generated cases.

The scalar and singleton return in ST0. The complex value returns its
real and imaginary parts in ST0 and ST1 respectively. The tagged record
uses a caller-provided result buffer. GCC and Clang test all routes in
C17 and C++17. For a default `long double` result changed to equal-sized
binary128, L2 identifies the exposed typedef change and the frozen caller
detects the lost ST0 result. The relink control preserves the result.
Alternate compiler formats and packed x87 fields require separate rules.

### SysV variadic cursor composition

The [variadic cursor model](../formal/lean/AbiLean/SysvVariadicCursor.lean)
connects the caller's allocation to `va_arg` for `unsigned long`, `double`,
a naturally aligned INTEGER/SSE record, and default `long double`. It
proves cursor agreement over any finite list of those types. A mixed value goes to the
stack if either required bank lacks a slot, leaving both register cursors
untouched. The x87 payload aligns the
overflow cursor to 16 bytes. The required SSE count includes named as well
as unnamed arguments. The ABI permits `%al` to report any upper bound up
to eight.

The 308 generated cases cover all GP/SSE counts for a nonempty named
scalar prefix with zero or one spilled stack word, and all four payloads.
A minimal 26-case schedule preserves payload identity, the relative cursor updates,
and the increase in the required SSE count. Absolute offsets are checked
in the full matrix. GCC and Clang run the matrix in C17 and C++17. An
assembly trampoline observes `%al`, and a separately compiled consumer
reads and compares the original and copied lists.

Moving a `double` from the ellipsis to the named prefix changes the first
unnamed argument seen by a frozen caller, even though the symbol still
resolves. L2 reports the changed public parameter list. A compatible
implementation-only relink preserves the result. Hidden differences in
which types the provider consumes, or how it interprets a format string,
require the focused L4 and frozen-client checks.

### Full-width named vectors on the SysV stack

The [vector stack model](../formal/lean/AbiLean/SysvVectorStack.lean) covers
named 128-, 256-, and 512-bit vectors under translation-unit settings that
enable their full width. A register vector spends one SSE index. A spill
takes an aligned slot for the whole vector and can raise the required
argument-area alignment. Lean proves translation in multiples of 64 bytes
for finite sequences of these vectors and ordinary arguments.

The 216 cases combine all ordered width pairs, six to eight occupied SSE
registers, and every eightbyte stack phase modulo 64. A minimal 105-case
schedule preserves both widths, relative locations, and the required frame
alignment. With six occupied registers both vectors fit, so one phase per
width pair gives nine cases. With seven occupied registers the second width
sets the phase period, giving 42 cases. With eight occupied registers the
larger width sets the period for the two spills, giving 54 cases. The full
matrix checks absolute locations. Assembly probes read
every vector lane, trailing scalars, and the actual stack base with GCC
and Clang in C17 and C++17. For a width the runner cannot execute, CI checks
the emitted stack realignment and records that it did not replay those
calls.

A 256-bit vector replaced by a stack-only record of the same size and
alignment still changes the calling convention. Both L2 frontends report
the exposed typedef change. A released caller on an AVX host distinguishes
the register argument from the replacement's read of the stack sentinel. A
control relink with the other compiler preserves the result. Per-function target
overrides and variadic vectors are handled by their separate matrices.

### oneDAL-relevant L2 representatives on Linux x86-64

Run `python -m abiforge.run.l2_representatives OUT --frontend clang` or
select `castxml`. Repeat `--family layout`, `--family calls`, or
`--family virtual` to restrict the run. Use a separate output directory per
frontend. The generator writes C++ sources, one frozen executable per family,
stripped DSOs, public CLI snapshots and comparisons, and a checked JSON
receipt. Clang supplies the LLVM call signatures independently of either
header frontend. The regular corpus's `struct_swap_fields` and
`by_value_struct_became_nontrivial` operators supply the corresponding edits.

| Representative | Independent observation and fault distinguished |
| --- | --- |
| Equal-width field swap | A frozen reader returns 29 instead of 17. Both field offsets reverse and the record stays eight bytes. |
| Stronger alignment | The same eight-byte record begins at byte 8 instead of 4 inside an enclosing record. The client queries the provider's offset without passing it an under-aligned object. |
| Nontrivial destructor | A four-byte value moves from a register to an indirect argument and from a register return to a hidden result pointer. The checker must attribute exactly the two changed argument positions and the one affected return. |
| Register class at constant size | A 16-byte result changes from floating-point plus integer registers to two integer registers. Both versions still return directly. |
| Late argument with an existing hidden result | The same edit affects the third source parameter after an integer and a floating-point parameter. The compiler still emits a separate leading result pointer. |
| Pointer, reference and assignment controls | Frozen pointer/reference calls keep returning 34 in total. User-provided copy assignment alone leaves all five LLVM call signatures stable. Other properties such as trivial copyability can still change. |
| Insert and reorder virtual slots | The two frozen calls through the secondary base return 19/17 after insertion and 18/17 after a swap. Checking only vtable growth would miss the swap. |
| Override in the primary or secondary base | Each frozen call reads the derived object's payload. The primary override reuses its slot. The secondary override also adds a primary entry, growing this complete vtable from 64 to 72 bytes. |
| Reorder polymorphic bases | The old client's baked-in base adjustment reaches the other subobject and reads 41 instead of 17. Both base offsets must change in the checker report. |
| Implementation-only controls | One per family checks the frozen workload and requires an empty ABI diff. |

These representatives cover the specified SysV AMD64 C++ decisions. ELF
withdrawals, actual SYCL queue dependencies, and two-rank collectives have
separate [oneDAL product witnesses](../research/onedal-coverage/product/README.md).

The recorded Linux runs contain 21 comparisons per frontend, plus the nine
baselines. [Clang receipt](../research/onedal-coverage/product/l2-representatives-clang.json)
and [CastXML receipt](../research/onedal-coverage/product/l2-representatives-castxml.json).

For the release verdict gate run
`python -m abiforge.run.l2_representatives OUT --frontend castxml --verdict-only`
(or select `clang`). This checks each generated binary pair with the compiler
or frozen-client witness, then requires the public verdict and CLI exit code
to agree. A risk warning fails the gate for a known binary incompatibility.
Omit `--verdict-only` to check diagnostic attribution too.

Two additional pairs exercise an exported callback registration signature.
Removing Clang's `trivial_abi` attribute from a nontrivial record changes
how an old callback receives the record by value. On SysV AMD64 the frozen
client's exit changes from 0 to 1. Applying the same edit to the reference
case preserves the client's result.

The return cases check the indirect call in LLVM IR and run the frozen
callback. Removing the same attribute on a one-word return changes an
integer-register result to a caller-provided buffer. Returning a pointer
and returning a three-word record preserve their respective calling
conventions. The table case calls the second of two named slots in a table
returned by the library. Reordering them selects the first implementation.
Changing only the second slot's value-passing ABI preserves both offsets and
changes what that implementation reads. A body-only control preserves the
result.

Replay the duplicate-export experiment on glibc Linux with patchelf 0.19+
and two frozen executables. Each client must run successfully with no
arguments and import the shared symbol directly. Set LD_LIBRARY_PATH for
any supporting dependencies. The runner copies both DSOs to private release
directories, traces bindings in each client, and checks the top-level
directory comparison verdict and CLI exit.

```sh
python -m abiforge.run.duplicate_provider "$DPC_DSO" "$CPU_DSO" "$DPC_CLIENT" "$CPU_CLIENT" "$SHARED_SYMBOL" "$OUT"
```

[Linux oneDAL 2025.9 CPU/DPC binding and release verdict](../research/onedal-coverage/product/duplicate-provider.json)

### Cross-checks on released libraries and compiled clients

Use the export accounting replay to check whether a report accounts for
names that GNU readelf sees disappear between ELF releases or regular ELF
and COFF archives of the same format. The receipt separates
unattributed names from a timeout and retains the finding kinds behind each
match. A parameter change or the disappearance of a dependency leak can
account for a removed name.

```sh
python -m abiforge.run.elf_export_accounting OLD.so NEW.so --out RESULTS
```

For LLVM bitcode, compare the function-definition and direct kernel names
printed by Clang and llvm-link. Use `--llvm-dis` with a compatible disassembler
to inventory bitcode that can be disassembled but fails the linker's verification.
The receipt preserves each tool's status and the target triple reported by the
second tool. Both tools share LLVM's reader. Their agreement covers names only.

```sh
python -m abiforge.run.llvm_bitcode_oracle MODULE.bc --out RESULTS
```

The SYCL image campaign covers both indexed ELF device images and standalone
OpenCL SPIR-V. It checks kernel and target removals, known scalar argument ABI
changes, byte-order controls, saved snapshots, and refused inputs.

On Debian amd64, comparing packaged zlib 1.2.13 and 1.3.1 with each release's
own headers reports `NO_CHANGE` in both directions. Comparing the stripped
libraries alone reports `UNCONFIRMED`. A client built against each release
compressed and decompressed a buffer with both libraries. This checks the
runtime paths of `compress` and `uncompress`.

For the GCC 14 i386 `c_core` optimization rebuild, the default Debian build
reports `COMPATIBLE`. With `-fstack-protector-strong`, the old library imports
`__stack_chk_fail` and the optimized library drops it. The independent import
check licenses `COMPATIBLE_WITH_RISK`. A client linked once against the old
library called `fill_rec` and `add_ints` successfully with both under QEMU.

For the MinGW GCC 14 `cxx_stdlib` rebuild, the scope of the client matters.
The DLL built at `-O0` exports `_ZNSt11char_traitsIcE6lengthEPKc`.
An executable linked through its import library has an actual import for
that name from the DLL. The `-O2` export directory lacks it. This validates
the reported removal for an export-table client. Under Wine 10 the same executable succeeds with the old DLL and fails on
the missing import with the optimized DLL. A separately linked client calls
all three functions from the public header successfully with both DLLs.
