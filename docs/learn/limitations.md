---
doc_type: explanation
audience:
  - library-maintainer
level: intermediate
canonical_for:
  - platform-support-matrix
summarizes:
  - static-and-header-only
lifecycle: active
generated: false
---

# Limitations & Known Boundaries

`abicheck` is designed to catch real ABI and API breaks with high accuracy, but has specific
limitations you should understand before relying on it in production.

> **Conceptual companion.** This page is the *practical* boundary list. For the
> *why* — which evidence (symbols, debug info, headers, source, runtime, bundle)
> lets any tool see a given change at all, and what no artifact comparison can
> prove — see [Evidence & Detectability](evidence-and-detectability.md).

---

Setup failures — a frontend that will not parse, a rejected toolchain, a
missing dependency — are not limitations of the model and live in
[Troubleshooting](../use/troubleshooting.md), which also carries the
diagnostic decision tree for unexpected verdicts.

## Platform support matrix

| Platform | Binary format | Binary metadata | Header AST (castxml) | Debug info cross-check |
|----------|--------------|:---------------:|:--------------------:|:----------------------:|
| Linux | ELF (`.so`) | Yes (pyelftools) | Yes (GCC, Clang) | Yes (DWARF) |
| Windows | PE/COFF (`.dll`) | Yes (pefile) | Yes (MSVC, MinGW) | Yes (PDB) |
| macOS | Mach-O (`.dylib`) | Yes (macholib) | Yes (Clang, GCC) | **No** |

**Header AST analysis** (via castxml) is available on all platforms. castxml is
maintained by Kitware and available via conda-forge, Homebrew, apt, or direct download.

**Debug info cross-check** uses DWARF (Linux only) and PDB (Windows). PDB
support extracts struct/class/union layouts, enum types, calling conventions, and
toolchain info from PDB files produced by MSVC (`/Zi` flag). Use `--pdb-path` to
specify the PDB file location if automatic discovery fails. **Mach-O has no
debug-info cross-check**: `abicheck` has no Mach-O debug-map/DWARF reader
today, so a headerless macOS `.dylib`'s own binary/debug-info evidence is
always L0 (exports + load-command metadata) only, even when the binary
carries debug info — this is about the L0/L1 binary-evidence layers
specifically, not the whole scan. `-H` (via either header-AST frontend,
castxml or `--ast-frontend clang`) is the way to get past exports-only
binary evidence on this platform; `--sources`/`--build-info` can still
attach L3–L5 build/source evidence independently of the platform. See
[Architecture](architecture.md) and the
[platform evidence table](../reference/platforms.md#what-no-headers-actually-means)
for the full picture.

**"Yes" above means implemented capability, not per-toolchain CI-proven
maturity.** Windows in particular has more than one toolchain path with very
different validation status — see the next section before relying on a
specific Windows toolchain in production.

---


### Windows toolchain distinction

Windows support depends on the compiler/toolchain used for headers and binary production:

Two distinct paths have different maturity — don't read "MSVC" as a single status:

| Toolchain / path | Status | Notes |
|----------|--------|-------|
| MinGW (GCC) | **Experimental** | Covered by current CI smoke/integration jobs. |
| MSVC PE/COFF + PDB — *binary & verdicts* | **Parsers unit-tested; MSVC e2e non-blocking** | The PE/PDB parsers have (blocking) unit tests. The `msvc` (`integration.yml` Windows leg) end-to-end lane asserts MSVC+PDB verdicts (PDB layout depth best-effort) but runs `continue-on-error` (informational, does **not** block CI) until proven stable — treat MSVC verdicts as experimental. |
| MSVC `castxml` + `cl.exe` — *native header/type analysis* | **Untested in CI** | Expected to work in many cases, but this native header path is not yet validated end-to-end. |

Tracked ABICC compatibility issues for this area: **#9, #50, #56, #121**.
For detailed matrix + per-issue notes, see [Platform Support](../reference/platforms.md#windows-toolchain-support-matrix).

## Header / Binary Mismatch Risk

**The most important limitation.** `abicheck` uses `castxml` to parse headers and
compares the result against the compiled `.so`. If the headers passed to analysis
don't exactly match what was compiled, results will be unreliable.

**This happens when:**
- You pass generic system headers but the library was compiled with custom `#define` flags
- Preprocessor macros change the public API surface (`#ifdef FEATURE_X`)
- Third-party dependency headers differ between versions
- Platform-specific code paths (`#ifdef __linux__`) differ between compile and analysis environments

**Mitigation:**
- Always use the exact same headers that were used to build the `.so`
- Pass the build's include roots, dialect, and defines to the header frontend
  via `.abicheck.yml`'s `compile:` block so every run is reproducible:
  ```yaml
  compile:
    options:
      - -std=c++20
      - -DFEATURE_X
  ```
  (`abicheck dump libfoo.so -H foo.h -I include/ --config .abicheck.yml`; see
  [Compile context for header parsing](../use/evidence-depth.md#compile-context-for-header-parsing-l2))
- To fail CI on any change, including compatible ones, use `--set severity.preset=strict`.

On Linux x86-64 and AArch64, changing Clang's `-fclang-abi-compat` can turn a by-value
C++ argument into an invisible reference without changing its exported name.
Re-dump both sides with the Clang frontend and their respective build options.
The probe covers unambiguous free functions taking small classes with
deleted constructors and one or two integer fields. It can track multiple
such arguments alongside ordinary integer and pointer parameters. On
AArch64 it also observes small integer records with a nontrivial destructor
when `[[clang::trivial_abi]]` changes their argument or result convention.
Both sides need supported compiler lowerings. Overloads, pointer wrappers
and mismatched targets receive no inference from this probe.

Use the matching compilation database for each release. For example,
with the Clang frontend selected in the project configuration, run

```sh
abicheck dump lib.so -H api.h --build-info compile_commands.json --depth headers
```

The header scan keeps Clang ABI compatibility modes, i386 register and
cleanup options, struct-return mode, double alignment, long double width
and target OS macro switches in command order. It also replays common x86
SSE and AVX switches, including `-mavx2`, `-mavx512f` and their disabling
forms. A vector argument following eight doubles already travels on the
stack on Linux SysV AMD64. An ISA change alone need not move it.
After seven doubles, packing a preceding record can free the last
register by moving the record to memory. A zero-offset vector may still
use registers inside a packed wrapper. Under Clang's `ms_abi` the number
of pointers for a raw wide vector can change while the wrapper keeps
a single pointer. These Linux x86-64 C checks need the provider compiler
and its target flags on each side, including for CastXML. They do not
cover arbitrary aggregates, variadic arguments or C++ class semantics.

If multiple translation units directly include the header, the first
match wins. Use `build.compile_db_filter` in `.abicheck.yml` to select
the intended unit. When none includes the header, the scanner checks
the ordered option histories and target settings before using a fallback.
Conflicting vector settings (including `-march`) trigger a warning and
withhold vector register widths on that side unless an explicit host
ISA selection resolves the ambiguity. A matched build-info context
supersedes the entire fallback. Architecture-specific `-Xarch_` operands
stay outside the unscoped Linux host flags. `-Xarch_host` applies to the
host. Unrelated i386 and C++
record call observations remain available if their options agree.
A clean comparison with missing options cannot establish call compatibility.

### System-include auto-detection (and what it does *not* fix)

The `clang` frontend now auto-detects the host C++ standard library the way
`castxml` always has (it probes `g++ -E -v` and injects the system include dirs),
so a bare `scan -H include/` finds `<cstddef>` without extra flags. This is
**system headers only** — it cannot guess your project's own `-I` roots, `-D`
feature macros, or the exact `-std`. Disable it with `--nostdinc`, an explicit
`--sysroot`, or `ABICHECK_AUTO_SYSTEM_INCLUDES=0`.

In C++ mode the Clang frontend also skips automatic GNU include paths
when you select a library with `-stdlib=` or supply its headers through
`-stdlib++-isystem`. Install the selected headers on the scan host and
pass each build's actual options. For example, a record holding a
`std::string` can change size between libstdc++ and libc++ even when a
C-linkage function accepting that record keeps its name.

For stripped Linux i386 C libraries, pass the target (for example,
`--target=i386-linux-gnu` or `-m32`) and the real return and stack options
on **both** dumps. Clang can confirm changes between memory and integer
register returns, caller and callee cleanup, or the number of arguments
passed in registers with `-mregparm`. The probe supports ordinary fixed
32-bit integers and pointers. It skips variadic calls, aggregates passed
on the stack and unknown lowerings. A higher limit that moves no additional
argument into a register produces no finding. ELF names alone cannot distinguish
these conventions. Re-dump older snapshots to collect this evidence.

!!! danger "Scope divergence: missing L2 context can turn internal cleanups into false BREAKING"
    The header AST (L2) is what tells `abicheck` which symbols are **public**. If
    the headers cannot be parsed — because the compile context above is missing —
    the scan has only the binary, so it treats the export table as the surface and
    flags the removal of *internal* symbols (e.g. macro-guarded `detail::`/`impl::`
    helpers, or statically-bundled third-party routines) as BREAKING. These are
    **missing-context artifacts, not real breaks**: supply the include roots /
    dialect / defines (so L2 parses) and they demote to COMPATIBLE. Always read
    the scan's coverage block — if L2 is `not_collected`, treat any BREAKING on an
    `impl`/`detail`/`internal` symbol with suspicion and fix the header context
    first.

---

## Stripped Production Binaries

Stripping debug information removes the independent layout evidence from
DWARF (`L1`). Dynamic symbols (`L0`) and public headers (`L2`) remain useful.
On Linux x86-64, supply each release's matching headers, target and build
flags. The checker can then detect field offsets, packing and selected
calling convention changes even for stripped libraries. Missing flags or
stale headers can hide these differences.

For C declarations using `typeof`, the Clang probe can recover qualified
pointer types in named fields of file-scope structs and unions. CastXML
uses the Clang sidecar for expression-derived array and function pointers.
If the compiler cannot resolve the declaration, the spelling alone may
be insufficient to establish compatibility.

Use `--debug-info` to point abicheck at separate debug files
(distro debuginfo packages, build-id trees, or dSYM bundles). abicheck
automatically searches for debug artifacts via a resolver chain. For
Fedora/RHEL, set `.abicheck.yml`'s `debug.debuginfod: true` to fetch debug
info by build-id from debuginfod servers. See the
[CLI usage guide](../use/cli-usage.md) for
details. See
[Evidence & Detectability](evidence-and-detectability.md) for the full evidence
model.

---

## Template Instantiation

C++ template instantiations with complex type parameters can produce unexpected results:
- Explicit instantiations in `.so` are analyzed; implicit instantiations in headers are not
- Template specializations may not all be captured
- `case17_template_abi` in the examples demonstrates a detectable case

**Mitigation:** Use explicit template instantiation (`template class Foo<int>;`) for
ABI-sensitive types you want to guarantee are tracked.

---

## `COMPATIBLE` Does Not Mean "Invisible"

`COMPATIBLE` changes are detected and reported — they are not silent. Examples:
- Adding a new export symbol is `COMPATIBLE` but grows the library's API surface
  (relevant for semver policy: additive changes may still require a minor version bump)
- Enum member addition is `COMPATIBLE` but can affect exhaustive `switch` statements

A bare `compare` never fails on
`COMPATIBLE`/addition findings at all (legacy exit scheme: `0` compatible,
`2` source break, `4` ABI break — additions don't raise either). To block
on them, set any severity value — `severity.preset`, or a per-category key
in `.abicheck.yml`'s `severity:` block (e.g. `addition: error`) — which
switches `compare` to the severity-aware exit scheme and makes an
error-level addition finding exit `1`. The switch is unconditional: there is
no manual scheme selector to pin the legacy mapping instead (the CLI flag
and config key that used to do that were removed), so a severity setting
always takes effect. See [Exit Codes](../reference/exit-codes.md) for the
full contract — exit `2` under the severity-aware scheme means an
error-level `potential_breaking` finding, not a `COMPATIBLE` addition.

---

## Inline / Header-Only Code

Functions defined entirely in headers (inline, `constexpr`, template) may not appear
in the `.so` symbol table. By **default** (binary + headers only, no `--sources`),
abicheck analyzes the public exported ABI — header-only changes that don't affect
exported symbols will not be detected. **L4 source ABI replay** (`--sources`) substantially closes this gap; see [Source & Build
Data](build-source-data.md#source-abi-replay-findings-l4) for the full list of
L4-only change kinds, and the next section for the residual that even L4 cannot see.

For the full compatibility model of a header-only (or static) library — what
still needs checking once there's no separate compiled artifact, and why
source-level evidence is the only way to check it at all — see [Static &
Header-Only Contracts](static-and-header-only.md).

---

## Source-only changes invisible to binary/object analysis

Some C++ changes are real source/API breaks that leave **no trace in the
compiled object** — the two `.so` files are ABI-identical. Comparing only
binaries (or stripped / DWARF-only builds) reports `NO_CHANGE` for them. This is
intrinsic to comparing *built artifacts*, not a bug.

abicheck addresses this with its layered model (see
[Architecture](architecture.md)). Each layer recovers signals the layers below
cannot see:

The internal label names below map onto the `L0`–`L2` evidence codes used
everywhere else in the docs (see
[Evidence & Detectability](evidence-and-detectability.md)):

| Evidence code | Internal label | Data source | Recovers |
|:-------------:|----------------|-------------|----------|
| `L0` | `elf_only` | symbol table only | symbol add/remove, versioning |
| `L1` | `dwarf_aware` | DWARF/PDB (needs `-g` / `/Zi`) | struct layout, field offsets, enum values, calling convention, struct packing |
| `L2` | `header_aware` | public headers via castxml | source-level qualifiers — `final`, access, ref-qualifiers, `inline`, `noexcept`, `explicit`, **default-argument values**, **`const`/`constexpr` constant values** |

So whether a change is detectable depends on the evidence you give abicheck. The
first three columns are the **artifact tiers** (L0–L2, no source parsing); the
fourth is abicheck's own **L4 source ABI replay** (`--sources`) — not a separate external tool:

| Change | object/DWARF | header (castxml) | abicheck L4 (`--sources`) |
|--------|:---:|:---:|:---:|
| Class gains `final` ([`case125`](../reference/examples/case125_class_became_final.md)) | ❌ invisible | ✅ `type_became_final` | ✅ |
| Method access narrowed ([`case34`](../reference/examples/case34_access_level.md)) | ❌ invisible | ✅ `method_access_changed` | ✅ |
| Ref-qualifier change (`& → &&`) | ❌ (DWARF has no ref-qual) | ✅ `func_ref_qual_changed` | ✅ |
| Default argument removed/changed ([`case123`](../reference/examples/case123_default_argument_removed.md), [`case32`](../reference/examples/case32_param_defaults.md)) | ❌ invisible | ✅ `param_default_value_removed` / `_changed` | ✅ `default_argument_changed` |
| `const`/`constexpr` constant value changed ([`case124`](../reference/examples/case124_header_constant_value_changed.md)) | ❌ invisible (internal linkage, no symbol) | ✅ `constant_changed` | ✅ `constexpr_value_changed` |
| `#define` macro constant changed ([`case156`](../reference/examples/case156_public_macro_removed.md)) | ❌ invisible | ✅ `public_macro_value_changed`/`_removed`; other changed replacements as `public_macro_expansion_changed` | ✅ `public_macro_value_changed`/`_removed` |
| Inline/`constexpr`/template function *body* change (signature unchanged) | ❌ invisible | ❌ (declaration only; body not modelled) | ✅ `inline_body_changed`/`template_body_changed` |
| Public header-only inline function *removed* entirely ([`case157`](../reference/examples/case157_inline_function_removed.md)) | ❌ invisible | ❌ (no exported symbol to compare) | ✅ `inline_function_removed` |
| Uninstantiated template signature changed ([`case122`](../reference/examples/case122_template_signature_uninstantiated.md)) | ❌ invisible | ✅ `header_only_function_params_changed` | ✅ |
| Uninstantiated template body changed | ❌ invisible | ❌ (declaration only; body not modelled) | ✅ `template_body_changed` (a template that disappears entirely is `uninstantiated_template_removed`) |

The upper rows are recovered by **supplying public headers** (L2/`header_aware`)
— note that several (default-argument values, `const`/`constexpr` constant
values) leave *no symbol at all* in the binary, so only header analysis can reach
them. For `#define`, L2 records every macro that the
public headers leave defined, including the headers that they include from
their own directory tree. It evaluates integer constant expressions, such as
`(-5)`, `(1 << 3)`, `4096UL` or `MAKE_VERSION(1, 2)`, for the target of the
parse, and compares string and floating literals by value. It reports a removed
macro, another value, and a parameter list that no longer accepts the old calls.
When a replacement has no evaluated value, such as an attribute or a cast to a
library type, only a different number inside the same text counts as another
value. `analysis_assurance.notes` names a macro whose text changed in another
way, one that depends on a different compiler or `-D` setting, one that a
`push_macro` pragma saves, and inventories from different frontends. Include
guards and names with a leading underscore are left out.
A change of type alone, such as `1` to `1U`, gives no finding.
Inline and template bodies require broader evidence.
See [Source ABI replay findings (L4)](build-source-data.md#source-abi-replay-findings-l4)
for the full list and its evidence limits.

> Constant extraction is deliberately scoped to the **user-provided public
> headers** — `const`/`constexpr` values pulled in transitively from system or
> private headers are *not* reported, so the finding stays a real public-API
> contract change rather than third-party noise.

### Recommendation: feed abicheck `.so` + debug info + headers for the best result

The three tiers are additive, and the **maximum-coverage configuration is a
single comparison of debug-enabled libraries with their public headers supplied**:

```bash
# Build (or obtain) BOTH versions with -g, then compare WITH headers:
abicheck compare libfoo_v1.so libfoo_v2.so \
    --header old=include/v1/foo.h --header new=include/v2/foo.h
```

This combination gives you all three tiers at once:

- **`.so` + DWARF (`-g` / `/Zi`)** → ground-truth *emitted* ABI: struct layout,
  field offsets, alignment/packing, enum values, calling convention — exactly as
  the compiler produced them.
- **public headers (castxml)** → source-level API surface the binary cannot carry:
  `final`, access, ref-qualifiers, `noexcept`/`explicit`, **default-argument
  values**, and **`const`/`constexpr` constant values** (which have no symbol).

These three artifact tiers are layers **L0–L2** of the [five-source evidence
model](evidence-and-detectability.md). Two further layers refine the result
without ever overriding an artifact-proven break: **L3** build context
(`-p build/`, the exact ABI-affecting flags) and **L4** source/build/source packs
(`--build-info`, recovering macro/`constexpr` and
uninstantiated-template facts). They are optional but raise confidence and
localize findings — see [Source & Build Data](build-source-data.md).

Comparing a **stripped release binary with no headers** gives only `elf_only`
coverage (symbol add/remove) and will silently miss every layout and
source-level break above. If you ship stripped, build a **debug copy purely as an
analysis input** and compare that with headers — even though the shipped artifact
stays stripped. (See [Stripped Production Binaries](#stripped-production-binaries)
if you can only obtain debug info as separate files.)

---

## Static / import library archives (`.a`, `.lib`)

`dump` and a full `compare` analyse
**single linkable images** — shared libraries (`.so`, `.dll`, `.dylib`) and
individual object files — not static/import library archives (`.a` on Unix, `.lib` on Windows, both `ar`-format member
containers). This is a current limitation, not a permanent exclusion (see the [vision](../contribute/vision.md) and [goals](../contribute/goals.md#non-goals) for the bounded investigation that is recorded): a static archive has no runtime
ABI surface for abicheck's verdict semantics to be built on. See [Project
Goals → Non-goals](../contribute/goals.md#non-goals) for the full reasoning.

Two questions are answered for an archive. `compare OLD.a NEW.a` compares the
link names of two regular ELF archives, or of two regular COFF archives; it
says nothing about types or layout. And for an ELF static archive, `compare
--no-baseline libfoo.a -H include/` audits declared-vs-defined symbols, using
the archive's own symbol index as its export table (see
[Single-build audit](../integration/scenarios/single-build-audit.md#a-static-archive-as-the-operand)).

Handing a `.a`/`.lib` to `dump` produces a **clear, actionable error** rather
than a misleading "unknown format" message or a traceback:

```text
'libfoo.a' is a static/import library archive (.a/.lib). Use `compare OLD NEW`
with two regular ELF or two COFF archives, or `compare --no-baseline LIB.a -H
include/` for the single-build ELF audit.
```

For the full compatibility model of a static (or header-only) library —
what's still worth checking without a dynamic ABI boundary, and the
recommended practical workaround (building a purpose-built shared object
from the same sources so abicheck has a real artifact to compare) — see
[Static & Header-Only Contracts](static-and-header-only.md).

---

## Indirect-function (`ifunc`) resolver selection

A GNU indirect function exports one name whose concrete implementation is
chosen at load time by a resolver function running on the target machine.
abicheck reports the *adoption or removal* of that mechanism
(`ifunc_introduced` / `ifunc_removed`, demonstrated by
`case29_ifunc_transition`), because that much is visible in the symbol table
and the relocation kind.

What it cannot report is a change **inside** the resolver — the same exported
name, the same relocation, but different selection logic, so a different
implementation binds on the same host. Two artifacts that differ only in
resolver logic are indistinguishable to any static comparison: the decision
that changed is taken at run time from CPU-feature probes, and neither
artifact records which branch it would take. Verifying that class of change
needs the runtime methods described in [Assurance
Methods](assurance-methods.md), not an artifact comparison.

---

## Include-guard / configuration-macro collisions

A header-only library's include guard or configuration macro can collide with
an identically-named macro from an unrelated library, silently suppressing one
of the two definitions in a consumer's translation unit.

A collision exists only *relative to some other library's* macro namespace in a
particular consumer's include closure. abicheck compares two versions of one
library; nothing in either snapshot, at any evidence tier, establishes what a
third party defines, and the symptom — one definition never compiled — leaves
no trace in the artifacts being compared. Defend against it by prefixing every
public macro (guards included) with a project-unique token; see [Static &
Header-Only Contracts](static-and-header-only.md).

---

## ELF-Only Mode and Symbol Filtering

Run without header files — i.e. directly against `.so` binaries — abicheck
infers the public ABI surface from exported ELF symbols (`.dynsym`), falling
back to a strictly symbols-only view only when the binary also carries no
usable DWARF. Shared libraries often export symbols that aren't part of their
intended public ABI (statically-linked compiler runtime internals, transitive
C++ stdlib symbols, private-namespace C separators), so abicheck applies a
heuristic ABI-relevance filter to `.dynsym` — without it, comparing two builds
that differ in compiler/stdlib provenance can trigger hundreds of spurious
BREAKING findings. That filter runs **whether or not headers are supplied**:
`-H` improves type evidence and surface scoping, but does not bypass it.

For the exact filtered prefixes, the filter's known limitations, and how
header scoping works on PE/Mach-O, see [ELF-Only Mode and Symbol
Filtering](elf-symbol-filtering.md).

---

**Ladder:** ← [ELF-Only Mode and Symbol Filtering](elf-symbol-filtering.md) · Concepts c2 · The evidence model · [Architecture](architecture.md) →
