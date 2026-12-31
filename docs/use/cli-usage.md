---
doc_type: how-to
audience:
  - library-maintainer
level: beginner
canonical_for:
  - cli-surface
lifecycle: active
generated: false
---

# Core CLI Workflows

## Choosing a command

For an agent tool description, use these three lines.

> Compare two native libraries or saved ABI snapshots.
> See `abicheck compare --help` for side-specific headers and the JSON result.
> For coverage of a release matrix with existing reports, see `abicheck aggregate --help`.

## Find a flag or inspect the CLI

Use `--help-topic list` on `compare` or `dump` to find relevant options.
A topic groups related flags. A flag name shows the full entry. Include
the leading dashes with `=` to distinguish a flag from a topic of the same name.

```bash
abicheck compare --help-topic list
abicheck compare --help-topic headers
abicheck compare --help-topic=--output
abicheck compare --help-topic exit-codes
abicheck dump --help-topic compression
```

For tools, `abicheck --help-json` writes one JSON document to stdout.
Use `compare --help-json` or `dump --help-json` to request a smaller document.
These calls require no input files and run no analysis.

```bash
abicheck --help-json | jq '.commands | keys'
abicheck compare --help-json | jq '.options["--output"].formats'
abicheck dump --help-json | jq '.options["--compression"].choices'
```

Check `schema_version` (`abicheck.cli.v1`) before reading a document.
`version` identifies the build. Each command lists positional `arguments` in order,
`options` keyed by the longest primary spelling, and nested `commands` where
applicable. The `flags` array includes short aliases. `multiple` indicates
repeatable options. Only literal scalar defaults appear under `default`.
Use `topics` for the available help groups.
The catalog describes accepted syntax. Input-specific rules still apply,
including [exit codes](../reference/exit-codes.md) outside the default pair
comparison. Use the [full CLI reference](../reference/cli-reference.md)
for details.

## Compare a saved baseline

Save the baseline with its own headers. The output suffix selects zstd
compression. Supply only the new headers when comparing the saved surface
against a live build.

```bash
abicheck dump "old build/libfoo.so" --header "include v1/foo.h" -o baseline.abicheck.json.zst
abicheck compare baseline.abicheck.json.zst "new build/libfoo.so" \
  --header "new=include v2/foo.h" --severity-preset default \
  -o summary-json=- -o json=report.json
```

The [compact summary](output-formats.md#compact-comparison-json) goes to
stdout. Keep the full report for investigation or aggregation. Capture the
process status even when JSON was written successfully.

When `compare` sends `json` or `summary-json` to stdout, stderr keeps warnings
and errors but omits routine progress. For a pair with evidence tables,
one line summarizes coverage. For example, `L3=present (reduced)->not_collected`
means the old build has reduced-confidence build evidence and the new build
has none. Use `-v` for the full tables and progress, or set
`ABICHECK_PROGRESS=1` for progress alone. Sending JSON only to a file keeps
the usual detailed stderr output.

For common syntax errors, `compare` prints a corrected command for a POSIX
shell. For example, `abicheck compare old.so new.so --json` exits 64
and suggests the following command.

```bash
abicheck compare old.so new.so -o json=-
```

The suggestion is never run automatically. Check paths and inputs before
retrying. Ambiguous requests may have no suggestion.

For a declared matrix, collect full reports as `reports/abi-report-<target>.json`
and supply the [expected targets](aggregate-reports.md#declaring-the-expected-target-set).

```bash
abicheck aggregate ./reports --manifest ./expected-targets.json -o json=-
```

Read `.compatibility.verdict` for analyzed targets, `.coverage.status` for
completeness, `.coverage.missing_required_targets` for the missing IDs and
`.gate.passed` for the CI decision. A matrix can report `NO_CHANGE` and
`partial` together and fail CI because a required target is missing.

## What abicheck is

**abicheck** checks C/C++ library compatibility on both API and ABI layers.
It is designed to be a practical, modern replacement for legacy ABI tooling in CI,
especially when you need structured output and automation.

abicheck is inspired by:

- [libabigail / abidiff](https://sourceware.org/libabigail/)
- [ABI Compliance Checker (ABICC)](https://lvc.github.io/abi-compliance-checker/)

Huge thanks to both projects for pioneering ABI compatibility analysis.

> **Not sure which command fits your situation?** See
> [Choose Your Workflow](../start/choose-your-workflow.md) — a decision guide that maps
> your artifacts (single library, release bundle, package, application, stripped
> binaries…) and CI policy to the exact command and options. This page covers
> the core `dump`/`compare` workflow; for the exhaustive, generated
> per-command flag list see the [CLI Reference](../reference/cli-reference.md).

## How to use abicheck

### 1) Compare two libraries directly (primary flow)

The simplest way — pass `.so` files and their public headers directly to
`compare`. Each library version gets its own header(s):

```bash
# Each version has its own header
abicheck compare libfoo.so.1 libfoo.so.2 \
  --header old=include/v1/foo.h --header new=include/v2/foo.h

# Multiple headers per version, with include dirs and version labels
abicheck compare libfoo.so.1 libfoo.so.2 \
  --header old=include/v1/foo.h --header old=include/v1/bar.h \
  --header new=include/v2/foo.h --header new=include/v2/bar.h \
  -I include/ --label old=1.0 --label new=2.0

# Shorthand: -H applies the same header to both sides
# (only when the header itself didn't change between versions)
abicheck compare libfoo.so.1 libfoo.so.2 -H include/foo.h

# Header directory input is supported (recursive)
abicheck compare libfoo.so.1 libfoo.so.2 -H include/

# Output formats
abicheck compare libfoo.so.1 libfoo.so.2 \
  --header old=v1/foo.h --header new=v2/foo.h -o sarif=abi.sarif
abicheck compare libfoo.so.1 libfoo.so.2 \
  --header old=v1/foo.h --header new=v2/foo.h -o junit=results.xml
```

#### Public headers vs. include roots

`-H/--header` and `-I/--include` look similar but answer different questions:

| Flag | Question | Role |
|------|----------|------|
| `-H` / `--header` (`--header old=`/`--header new=`) | **What** to analyse | The **public headers** — the files a consumer `#include`s. These *are* the API surface abicheck parses to decide what's public and to read types. Pass a directory to establish a public/internal boundary. |
| `-I` / `--include` (`--include old=`/`--include new=`) | **How** to parse it | The **include roots** — directories added to the parser's search path so the public headers' *own* `#include "…"`/`<…>` lines resolve. They are **not** analysed; they only make the parse succeed. |

Often a single `include/` is both the public header dir and the include root. But
they diverge when a public header pulls in a dependency from elsewhere — e.g.
`include/foo/api.h` doing `#include <bar/baz.h>` needs `third_party/` added as an
include root (`-I third_party`) even though `bar/baz.h` itself is not part of
`foo`'s public API. If the parser can't find an included file, add its directory
as an include root.

`compare` auto-detects each input: `.so` files are dumped on-the-fly, `.json`
snapshots are loaded directly.
You can mix them freely (see below).

If headers are not provided, `compare` uses whatever debug info is available
instead — DWARF (falling back to BTF/CTF) on ELF, PDB on PE — falling back further to L0
binary-metadata analysis (exported symbols plus platform-specific facts —
SONAME/dependencies/rpaths on ELF, machine type/imports/delay-load/hardening
on PE, install name/dependencies/rpaths on Mach-O — never a bare symbol
list) only when neither headers nor debug info are present. Only the ELF
path prints an explicit no-headers warning today; PE and Mach-O degrade the
same way without one. Less evidence means a weaker analysis that may miss
signature/type-level ABI breaks; see
[Evidence & Detectability](../learn/evidence-and-detectability.md).

### 2) Dump snapshots and compare later (for CI baselines)

When you want to cache ABI baselines as CI artifacts or commit them to the repo:

```bash
# Step 1: Dump snapshots (each version uses its own header)
abicheck dump libfoo.so.1 -H include/v1/foo.h --label 1.0 -o libfoo-1.0.json
abicheck dump libfoo.so.2 -H include/v2/foo.h --label 2.0 -o libfoo-2.0.json

# Step 2: Compare snapshots (no headers needed — already baked in)
abicheck compare libfoo-1.0.json libfoo-2.0.json
```

A JSON snapshot's evidence is fixed at `dump` time: `compare` loads it
verbatim, so passing `-H` at `dump` time (as above) means `compare` sees
the same full header-AST evidence either side captured, with no headers
flag of its own to pass and no re-resolution against DWARF/PDB/binary
metadata happening at compare time. The no-headers fallback described
above only applies when a *native binary* (`.so`/`.dll`/`.dylib`) is
compared directly with no `-H`; see
[Evidence & Detectability](../learn/evidence-and-detectability.md).

> **Going beyond a plain `.so` + headers?** C vs C++ mode, cross-compilation,
> feeding in the exact build flags (`-p build/`, evidence layer L3), embedding
> build/source evidence packs (L3/L4), resolving debug info that isn't in the
> binary itself, and `-v`/`--verbose` are all on their own reference page:
> [Evidence, Build-Context, and Debug Flags](dump-compare-flags.md).

### Related flags and pages

For the exhaustive, generated list of every command/subcommand/option (the
same `help=` text `--help-all` shows), see the [CLI Reference](../reference/cli-reference.md).

`compare` and `dump` each show only a curated, everyday subset by
default (`-H`, `--depth`, `--output`, and the like); the long tail —
toolchain overrides, debug-info resolution, per-category severity, release-
only knobs — folds behind `--help-all` on each command. Nothing is removed,
only hidden from the default view; every folded option still works exactly
as documented when passed explicitly.

Beyond the core `compare`/`dump` flow:

- [Evidence, Build-Context, and Debug Flags](dump-compare-flags.md) — language
  mode, cross-compilation, `compile_commands.json` (L3), evidence packs
  (L3/L4), debug artifact resolution, `--dry-run`.
- [Output Formats](output-formats.md) — `output.view` `show=...` filtering,
  `-o oneline=...`'s one-line summary, `output.view` `impact`/`root-cause`,
  redundancy filtering, SARIF/JUnit output, evidence-tier confidence, JSON
  schema.
- `--used-by`/`consumers.required_symbols` on `compare` scope the comparison to an
  application's actual imports or a plugin host's required entrypoints — see
  [Application Compatibility](appcompat.md) and [Plugin Systems](plugin-systems.md).
- Generating/validating/diffing Debian `dpkg-gensymbols`-style symbols files is
  a Python API only now (`abicheck.debian_symbols`), not a CLI subcommand — see
  [Debian Symbols File Integration](debian-symbols.md).

`--severity-*` (controlling exit codes and report labels) is covered in full
on [Severity Configuration](severity.md).

#### There is no `--profile` shortcut

An earlier revision offered `--profile NAME` (`ci-gate`/`release-cut`/`quick`)
to bundle a handful of flags into one token. It was removed in 0.6: it bundled three independent axes — evidence
depth, report rendering, and CI gate policy — behind one word, and a
rendering choice may never carry a gate setting. State the three
independently instead:

```bash
# What --profile ci-gate used to expand to
abicheck compare old.json new.json --depth headers -o review=- \
  --set severity.preset=default

# What --profile release-cut used to expand to
abicheck compare old.json new.json --depth source -o markdown=-

# What --profile quick used to expand to (-o oneline=... replaces the
# one-line summary; there is no depth-bundling replacement)
abicheck compare old.json new.json -o oneline=-
```

A project that wants `ci-gate`'s behavior on every run states depth, view,
and severity in `.abicheck.yml` instead of retyping a preset.

> `output.view` `show=...` filtering, `scope.show_redundant: true`, `-o oneline=...`'s
> one-line summary format, and `output.view` `impact`/`root-cause` are covered in full
> on [Output Formats](output-formats.md). `output.view`, `show_redundant`
> and the report-mode tokens are display-only and do not affect the verdict or exit
> code.

### 3) Mixed mode: snapshot baseline vs live build

```bash
# CI baseline snapshot vs current build
abicheck compare baseline-1.0.json ./build/libfoo.so \
  --header new=include/foo.h --label new=2.0-dev

# Live old build vs stored new snapshot
abicheck compare ./build-old/libfoo.so new-release.json \
  --header old=include/foo.h --label old=1.0-rc1
```

## Writing a snapshot: `-o/--output` versus shell redirection

Both work, and they are for different things.

Use **`-o/--output`** whenever a file is the deliverable — a CI step, a
baseline, anything a later step reads back:

```bash
abicheck dump libfoo.so -H include/ -o build/foo.abi.json
```

It is abicheck-owned output, which buys four things the shell cannot give you:

- **Atomic replacement.** The destination is written via a temporary file and
  `os.replace()`, so a serialization or write failure leaves the previous file
  intact and never a truncated one. `> foo.json` truncates the destination
  *before* abicheck starts, so a failed run leaves an empty file that the next
  step happily reads as a snapshot.
- **A real diagnostic and a stable exit code.** An unwritable destination
  reports `Cannot write to <path>: …` and exits 1; a missing parent directory is
  created rather than failing.
- **Native compression.** `.json.gz`/`.json.zst` suffixes (or an explicit
  `--compression`) select the storage envelope. Compression *requires* an output
  file: stdout is always plain JSON, and asking for a compressed stdout is a
  usage error rather than a corrupt pipe.
- **A clean separation of streams** that survives either way: machine-readable
  output on stdout, diagnostics on stderr.

Use **redirection or a pipe** when a stream really is the point — composing with
another process, not producing a file:

```bash
abicheck dump libfoo.so -H include/ | jq '.sections.functions | length'
```

Plain stdout is a supported, clean-JSON transport and is tested as such; it is
simply not the right tool for "write this file for the next CI step".

## Change classification and detection coverage

What each verdict (`BREAKING`/`API_BREAK`/`COMPATIBLE`/`COMPATIBLE_WITH_RISK`/`NO_CHANGE`)
means is covered in full on [Verdicts](../learn/verdicts.md); the per-case
matrix comparing abicheck, `abidiff`, and ABICC detection coverage across the
example catalog is the
[Tool Comparison & Benchmarks](../reference/tool-comparison.md) reference.

## Overriding one config key for one run: `--set`

`compare`, `dump` and `project capture-variants` accept `--set PATH=VALUE`,
repeatable, to set one `.abicheck.yml` key for that run without editing the
file:

```bash
abicheck compare libfoo.so.1 libfoo.so.2 -H include/foo.h \
  --set scope.show_redundant=true --set scope.public_symbols=[foo_init]

abicheck dump libfoo.so.2 -H include/foo.h -o libfoo.json \
  --set debug.dwarf_only=true
```

`PATH` is the dotted config key and `VALUE` is read as YAML, so `true`, `3`
and `[a, b]` have the same types they would have in the file. The value goes
through the same schema as the file: an unknown key, a wrong type or a
malformed assignment exits 64 and names the key. Precedence is explicit flag
over `--set` over `.abicheck.yml` over the built-in default. A key that has its
own flag (`contract` is `--contract`, `scope.exclude_headers` is
`--exclude-header`, and so on) is refused with the name of that flag, so each
option keeps one spelling.

Each command applies only the keys it reads, and refuses the rest with exit 64
rather than dropping them:

| Command | `--set` applies | Refused, exit 64 |
|---|---|---|
| `compare` | the keys its resolved config reaches, and the compile-context keys `compile.compiler`, `compile.frontend`, `compile.frontend_context`, `compile.lang`, `compile.nostdinc`, `compile.options`, `compile.std` and `compile.sysroot` (`build.*` and `sources.*` are not yet applied) | every other key, naming the command |
| `dump` | the same compile-context keys, `build.compile_db_filter`, `debug.format`, `debug.dwarf_only`, `debug.debuginfod`, `debug.debuginfod_url`, and the two `compile.*` toggles `ast_frontend_fallback` and `allow_unsupported_castxml` (CLI only: the typed API refuses them, since each is a process-wide environment setting) | every other key, including `compile.include_dirs` and `compile.defines` (their flags are `--include` and `--define`) |
| `project capture-variants` | `bundle_variants` (the whole block) | every other key |

`project plan` takes no `--set`: its config is the project-integration
`targets:`/`profiles:`/`checks:` document, which no `--set` key reaches. Nor do
`project validate`, `project history`, `deps tree`, `deps compare` or
`aggregate`, which read no key a `--set` can set. A directory or package
`compare` refuses every key its members do not receive. The full key list is in
[`config-keys-reference.md`](../reference/config-keys-reference.md).

In the typed API the same override is `config_overrides` on `CompareRequest`
and `DumpRequest`, and on the `run_compare` and `run_dump` functions. An
argument you set away from its default is kept, as an explicit flag is. The
compile-context keys resolve through the resolver `--set` uses, so a typed
override and `--set` give the same compiler, options, sysroot, frontend and
language.

## Dependency-stack commands

`deps tree`/`deps compare` (full dependency-closure resolution and
cross-sysroot ABI diffing, Linux ELF) and the `--follow-deps` flag are
covered with worked examples and exit codes on
[Migrating to the Current CLI](companion-commands.md#deps-tree). Packaging
integration — generating/validating/diffing Debian `dpkg-gensymbols`-style
symbols files — is its own page:
[Debian Symbols File Integration](debian-symbols.md).

## Architecture and runtime dependencies

For the internal pipeline and module map (dumper → checker → resolver → reporters),
see the [Codebase Overview](../contribute/codebase-overview.md) and the
[Architecture](../learn/architecture.md) concept page. For the runtime
dependencies (Python 3.11+, castxml, pyelftools, …) and per-platform setup, see
[Install abicheck](../start/install.md#requirements).

