# Scenario S5: Single-Build Audit, No Baseline

You want abicheck to run — surfacing internal-noise checks, cross-source
findings, a public-surface report — but there is nothing to compare against
yet: no prior release, no `accepted-main` history, nothing. This is scenario S5, and it is a **real, distinct** check kind, not a degraded form of
comparison — advisory by default, since there is no baseline-drift verdict
to gate CI on in the first place.

## The declared target: `compare --no-baseline`

This scenario is a *scope* of the one comparison product rather than a
second command: `abicheck compare --no-baseline CANDIDATE`, with OLD recorded in the `declared_absent` acquisition state. `scan` is retired with **no deprecation
window** once that migration completes, so treat
`compare --no-baseline` as where this scenario is going.

**It gets you there now.** The two defects that made this section read
"use `scan` instead" until 2026-09-09 — a stored `.abi.json` candidate
aborting with an `AssertionError`, and a live binary plus `-H` rendering an
empty result — are both fixed, and
`tests/parity/test_no_baseline_audit_corpus_parity.py` pins that
`compare --no-baseline` reports at least every check `scan` does — counted
per finding kind, so no capability is lost — across all eleven G20 audit
fixtures, while manufacturing no comparison of its own. It is a
no-capability-loss floor, not an assertion that the two produce
byte-identical reports: `scan`'s per-check coverage rows (status/detail/
providers) have no audit-report equivalent yet, see
[`known-gaps.md`](../../contribute/known-gaps.md).

## The CLI path: `compare --no-baseline`

```bash
abicheck compare --no-baseline build/libfoo.so -H include/
```

This runs the same cross-source/single-release checks
(`CROSS_SOURCE_EVOLUTION_CHECKS`, e.g. `exported_not_public`,
`private_header_leak`, `unversioned_exported_symbol`,
`rtti_for_internal_type`, `public_not_exported`,
`public_to_internal_dependency`, and the rest of the registered set) that
`scan CANDIDATE` (no `--against`) runs, and reports whatever it finds under
`findings[]`.

It also runs the **build-option hazard lint**. A public record whose member
is `wchar_t`, `long double` or a libstdc++ container (`std::vector`,
`std::map`, `std::unordered_map` and the other node or sequence
containers) can change size when a build or consumer uses a different
`-fshort-wchar`, `-mlong-double-64` or `-D_GLIBCXX_DEBUG` setting (padding
can absorb the member's change, so not every such record does). Only records
the public headers reach are reported. Real gcc
and clang runs witnessed each of those effects, and each is shipped as a
rule in abicheck's knowledge pack. Each matching record gets one
`build_config_layout_hazard` finding per rule. The finding is
`COMPATIBLE_WITH_RISK` and marked `candidate_side_enrichment`, and its
`observed_value` names the rule. Members behind a pointer, `std::string` and
`std::array` are not reported, because those options leave their size alone.
Members reached through a typedef or a nested record are not seen, so a clean
lint is a lower bound. `long double` is reported only for x86-64 binaries.

Two things to know about the report shape, both direct consequences of treating an audit as a comparison scope:

- **`changes[]` is always empty, and `verdict` is always `null`.** An audit
  reports no addition, no removal, and no compatibility verdict — the
  candidate-side findings live under `findings[]`. A consumer parsing
  `changes` off this report is reading the wrong key.
- **Every finding carries an evolution state**, which with OLD
  `declared_absent` is always `persistent` (the check fired) or
  `not_evaluated` (the check's evidence gate closed). `introduced` and
  `resolved` are unreachable here by construction: both assert something
  about a baseline this run was told does not exist.

`--header`/`--include`, `--sources`/`--build-info`, `--depth`, `--contract`,
`--policy`/`--suppress`, `--dry-run` and `-o/--output` all work. The export
accepts `json`, `markdown`, `sarif`, `junit` and `oneline`; `html` and
`review` are a declared usage error, because both render a *comparison*
(verdict badge, OLD → NEW counts, release recommendation) and an audit has
none of those — `oneline` is the closest honest equivalent to a review
digest. An `old=`-prefixed evidence input (`--sources old=…`) is a usage
error too: there is no OLD side for it to describe.

Exit codes: hygiene findings are advisory and never gate on their own, so a
clean run and a run reporting several findings both exit `0` **by default**.
Gating on a hygiene finding is opt-in, via the audit-gate axis
:
a `scan`-based gating job migrating to `compare --no-baseline` needs exactly
one addition to keep gating on a `BREAKING`/`API_BREAK`-classified finding —
add `--set severity.preset=default` (or `strict`) — which then exits `3`, never
`2`, so the hygiene gate can never be mistaken for a real compatibility
break; a non-gating job needs no change. The other orthogonal axes still
apply — see
[exit codes](../../reference/exit-codes.md#compare-no-baseline-single-artifact).

### Recipe: gate on "declared in a public header, not exported"

`public_not_exported` is `RISK`-classified, and the audit gate never fires
on a `RISK` finding. To make a declaration the build forgot to export fail
the job, promote the kind and opt into gating. Keep the accepted exceptions
in a suppression file, and set `unused_rules: block` so an exception that no
longer matches anything fails the job too:

```yaml
# declared-exported-policy.yml
unused_rules: block
overrides:
  public_not_exported: break
```

```yaml
# declared-exported-exceptions.yml
version: 1
suppressions:
  - symbol: MKLFreeTls
    change_kind: public_not_exported
    reason: "declared for Windows DllMain only; TICKET-123"
    expires: 2027-06-30
```

```bash
abicheck compare --no-baseline build/libfoo.so \
    -H include/foo.h -H include/foo_types.h -I include/ \
    --policy declared-exported-policy.yml --set severity.preset=default \
    --suppress declared-exported-exceptions.yml
```

Exit `3` means a declared symbol is not exported, and exit `1` means an
exception is stale. The `-H` set is the public contract: a declaration
reached only through `#include` from a header outside it is still reported,
but its description says the library may not owe that export.

#### The whole include directory

`-H` takes the whole include directory, so you need not list headers one by
one. A vendor tree often also ships headers that cannot share one
translation unit with the rest, or that belong to other packages. Leave
them out with `--exclude-header`. Excluded headers are never parsed, and the report
records which were left out. For Intel MKL installed from conda-forge,
whose `include/` also holds FFTW2/FFTW3 wrappers that redefine each other's
typedefs, plus the hwloc and ICU headers of other packages:

```bash
abicheck compare --no-baseline lib/libmkl_rt.so.3 \
    -H include/ \
    --exclude-header 'fftw/*' --exclude-header '*mkl_cdft*' \
    --exclude-header '*blacs*' --exclude-header '*scalapack*' \
    --exclude-header 'hwloc/*' --exclude-header 'unicode/*' \
    --policy declared-exported-policy.yml --set severity.preset=default \
    --suppress declared-exported-exceptions.yml
```

The first four patterns are required: without them the parse fails, and
the error names `--exclude-header` and the headers involved. The `hwloc/*`
and `unicode/*` patterns are optional, but they keep findings about other
packages out of the report. They also keep the run fast. Headers that fail
on their own are dropped automatically, but each one costs extra parses to
isolate.

#### One job per build variant

Run the gate once per variant the product ships (lp64/ilp64, threading
layer, shared/static), with the variant's own `-D` defines so the headers
declare what that variant ships. `--suppress` is repeatable: pass the
exceptions every variant shares and the variant's own file, and each rule
keeps its file in `disposition_audit.rules`. A rule is checked for staleness
in every job that loads it, so put a rule in the shared file only when every
variant needs it.

```yaml
# .github/workflows/declared-exported.yml (excerpt)
strategy:
  matrix:
    include:
      - {variant: lp64,         lib: lib/libfoo_lp64.so,  defines: ""}
      - {variant: ilp64,        lib: lib/libfoo_ilp64.so, defines: "-D FOO_ILP64"}
      - {variant: ilp64-static, lib: lib/libfoo_ilp64.a,  defines: "-D FOO_ILP64"}
steps:
  - run: >
      abicheck compare --no-baseline ${{ matrix.lib }}
      -H include/foo.h -I include/ ${{ matrix.defines }}
      --policy declared-exported-policy.yml --set severity.preset=default
      --suppress exceptions/common.yml
      --suppress exceptions/${{ matrix.variant }}.yml
```

### A static archive as the operand

`compare --no-baseline` also accepts an ELF static archive,
for products that ship `libfoo.a` (for example lp64/ilp64 variants) beside or
instead of a shared library:

```bash
abicheck compare --no-baseline lib/intel64/libfoo_lp64.a -H include/
abicheck compare --no-baseline lib/intel64/libfoo_ilp64.a -H include/
```

The archive's own symbol index (what `ar s`/`ranlib` writes, and what the
linker reads) is its export table: every global or weak symbol some member
defines, C++ names mangled. `public_not_exported` then reports each public
declaration no member defines, and `exported_not_public` each defined symbol
no public header declares. The run is the same audit as for a `.so`, with
three differences:

- `-H/--header` is required; without a declared surface there is nothing
  to audit.
- An archive with **no symbol index** (`ar S`, or a tool that omits it) is a
  usage error (exit `64`) telling you to run `ranlib libfoo.a`. It is never
  read as an archive that defines nothing.
- An archive has no dynamic section, so SONAME, `DT_NEEDED`, symbol
  versioning and visibility are not collected: `unversioned_exported_symbol`
  reports `not_collected`, and the run carries a coverage warning that says
  so. A hidden-visibility symbol is still listed, because a static link can
  resolve it.

Only archives whose members are all ELF objects for one target are read.
Thin archives, Mach-O or COFF/`.lib` members, and LLVM-bitcode members are
refused with a reason. `dump` rejects archives. A two-sided `compare` accepts two regular ELF
or two regular COFF archives and compares their link names.

## The Action: `mode: compare`, no baseline

0.6 retired `mode: scan` outright — the root Action's `mode: compare` now
exposes `--no-baseline` directly: omit both `old-library` and `abi-baseline`
and it runs the audit-only shape. So at the Action level, a no-baseline
audit — including one that needs L3/L4 evidence — goes through
`mode: compare` with `old-library`/`abi-baseline` both left unset:

```yaml
targets:
  libfoo:
    binary_pattern: "lib/libfoo.so*"
    checks:
      - channel: none
        depth: source   # or binary/headers/build -- an audit at any depth
```

```yaml
- uses: abicheck/abicheck/actions/check-target@c9e135a3233b6d45e9571533f71293fde458a469  # not yet in a tagged release; pin main or newer
  with:
    name: libfoo
    target-kind: library   # required -- app-consumer/plugin-contract have
                            # no scan-mode equivalent to --used-by / consumers.required_symbols
    baseline-channel: none
    depth: source
```

Set `baseline-channel: none`. `check-target` detects this and skips
[`resolve-baseline`](../../reference/resolve-baseline.md) entirely — it
never even attempts a baseline lookup, so this is not the same as an
unresolved `required: true` channel hitting `not_found` (a hard failure) —
which leaves `old-library`/`abi-baseline` both unset on the nested
`mode: compare` invocation, selecting its audit-only shape. A
`.abicheck.yml` `checks:` entry with `channel: none` defaults its own
`gate_mode` to `advisory`, matching this semantic.

See the [`check-target` reference](../../reference/check-target.md) for the
full bypass mechanics, and
[GitHub Action: Source Scans § Single-release audit](../../use/github-action-source-scans.md#single-release-audit-no-baseline)
for the equivalent one-step `mode: compare` (no baseline) wiring.

## When to move past this scenario

- **You now have something to compare against** → any other scenario; a
  no-baseline audit (`compare --no-baseline CANDIDATE` on the CLI,
  `baseline-channel: none` on the Action) is a starting point, not a
  permanent choice for a project that will eventually publish a release or
  track `main`.
- **`target-kind: app-consumer`/`plugin-contract`** — not supported with
  `baseline-channel: none`: `compare --no-baseline` has no `--used-by`/
  `consumers.required_symbols` equivalent, so an app-consumer/plugin-contract audit
  with no baseline has no scope to check against. Use `kind: library` for a
  no-baseline audit.

## See also

- [Which Scenario Am I?](../index.md) — the full scenario index.
- [`check-target` Action Reference](../../reference/check-target.md) — the full bypass mechanics and report shape.
- [GitHub Action: Source Scans](../../use/github-action-source-scans.md) — the one-step `mode: compare` (no baseline) equivalent.
