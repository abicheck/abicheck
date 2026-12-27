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
| Unnamed argument changes from double to int | A frozen SysV caller puts 17 in XMM0 and 29 in RSI. The callee returns 29. A body-only edit still returns 17. | L2 and L2 plus DWARF see the same prototype and explain the unverified variadic protocol. Count the missed client break separately. |
| A public macro needs another argument | The old executable returns 17 but its source stops compiling. A private macro edit keeps both clients working. | L2 and L4 replay both identify the public edit and leave the control clean. |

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
selected family to run in CI, including the Go provider. The `typeof` witnesses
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
