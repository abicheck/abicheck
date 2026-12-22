# Directed Clang upgrades on Linux L2

This complements the [paired switch campaign](CLANG_ABI.md). It tests how
equivalent driver arguments affect a client upgrading **in each direction**.
It also tests cases in which the binary stays equivalent but the comparison
profile changes. The checker receives one public header and stripped ELF.
It gets the provider's header flags in one scan and only the starting
dialect and optimization in the other. Linker scripts never enter the
header parser.

## Reproduce

Use Linux x86-64 with Clang 19, `ld.lld-19`, GNU binutils, GCC runtime
libraries, and the development headers for libstdc++ and libc++. Run from
the repository root. The temporary directories and generated reports can
stay outside the checkout.

```sh
python -m abiforge.run.clang_routes /tmp/routes-short.json
python -m abiforge.run.clang_routes /tmp/routes-full.json --full
python -m abiforge.run.clang_routes_verify /tmp/routes-short.json --reference /tmp/routes-full.json
python -m abiforge.run.clang_abi /tmp/pairs.json --full
python -m abiforge.run.clang_routes_verify /tmp/routes-short.json --reference /tmp/routes-full.json --previous /tmp/pairs.json
cd formal/lean
lake build
lake env lean --run ClangRoutesExport.lean | diff -u ../fixtures/clang_routes.csv -
```

The last Python command checks both campaigns before computing the union
of driver help entries. On Debian Clang 19.1.7 the first campaign exercises
35 of the 91 candidate spellings. The full directed replay adds 31, bringing
the union to 66. A parameterized entry counts once if at least one value
was exercised. The short run alone cannot claim options omitted from its
builds. These numbers include neutral controls. They measure the local
review queue, not the fraction of all ABI breaks the checker detects.

See the [remaining 25 candidates](CLANG_FRONTIER.md) for i386 calls and
the combined inventory across all three campaigns.

## Evidence

Every [scenario](model/clang_routes.py) has four driver invocations for
each side of an upgrade. Choices 0 and 2 implement one setting, 1 and 3
the other. A different spelling, override sequence, or equivalent search
path can give the same observation. The replacement includes a private
implementation change. The verifier requires different library digests
across the upgrade, including for the controls.

| Scenarios | What the experiment checks |
|---|---|
| shuffle, pragma | A randomized C field offset using a direct seed and a seed file, then nested Apple and native pack pragmas |
| ms-extensions, gnu-version, reentrant | Public field width gated by declspec support, GNU compatibility and thread flags |
| search, forced, system, sdk | Include search order, forced macros and headers, system paths and C++ SDK selection |
| link-map, visibility | Loss and restoration of the same public export via version scripts or visibility settings |
| delete | Removing and restoring a global allocation replacement is a risk under current policy |
| stdlib | libstdc++ versus libc++ names for an argument of type `const std::string *` |
| full-lto, thin-lto | Loss and restoration of a plugin entry point with real LLVM bitcode linked by LLD |
| vfe, stack-align, realign, tune, split | IR confirms private code-generation settings while the public contract stays fixed |

The harness checks sections after stripping. A fixed C loader calls only
the size or offset probe and checks symbol lookup against dynamic exports.
The ABI checker never receives those measurements. For shape changes the
verifier compares both old and new bit values with the measured bytes.
A separate regression compiles a client for a stable C entry point and
checks serialized snapshots of a record containing a real `std::string`.
On this host the record is 32 bytes under libstdc++ and 24 under libc++.

## Schedule and limits

[Lean](../formal/lean/AbiLean/ClangRoutes.lean) distinguishes the old
setting, new setting and profile refusal. It proves the representative
preserves that key. The minimum number of comparisons for the observed
results assumes distinct keys are distinguishable. Preservation assumes
observations agree within each key. The exhaustive replay checks both
premises for the two witnesses, both ELF digests and both sets of typed
checker findings. Recheck after changing a compiler, header or policy.

| Profile rule | Scenarios | Builds per scenario | Comparisons per scenario |
|---|---:|---:|---:|
| Same profile | 17 | 4 | 4 |
| Two groups of two choices (sdk) | 1 | 6 | 8 |
| One group of two and two individual profiles (forced, reentrant) | 2 | 6 | 8 |
| Total | 20 | 86 | 92 |

The full grid uses 160 builds and 320 comparisons. A single provider can
serve several comparisons. Lean bounds provider count separately and
Python independently enumerates all 256 subsets of the eight possible
provider builds per scenario. CI checks the Lean export, runs the reduced
matrix on PRs and repeats the exhaustive comparison on schedule and manual
dispatch.

| Full replay | Breaking found | Breaking missed | Breaking refused | Compatible additions | Allocator risks | Controls accepted | Controls refused |
|---|---:|---:|---:|---:|---:|---:|---:|
| Provider flags | 80 | 0 | 16 | 16 | 8 | 188 | 12 |
| Default flags | 24 | 72 | 0 | 16 | 8 | 200 | 0 |

A refusal earns no coverage credit. Controls require NO_CHANGE and allow
only the listed pre-existing header visibility or ownership warnings.
The rows include repeated outcomes. A private optimization control proves
only that the specific public fixture stayed stable. It cannot establish
that the flag is safe in every library.
