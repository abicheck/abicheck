# Clang driver options on stripped Linux libraries

This campaign tests C and C++ on Linux x86-64 SysV with Clang 19,
libstdc++, GNU binutils and the Clang header frontend. Each pair has its
own public header, a released library and a replacement with a private
implementation edit. The header bytes stay fixed. The library bytes must
change even for the controls. Every build uses `-O2 -g0 -fPIC -shared -s`.
The runner rejects debug sections and checks the evidence in each snapshot.

## Reproduce

Run from the repository root in the development environment.

```sh
python -m abiforge.run.clang_abi /tmp/clang-short.json --cc clang-19
python -m abiforge.run.clang_abi /tmp/clang-full.json --cc clang-19 --full
python -m abiforge.run.clang_abi_verify /tmp/clang-short.json --reference /tmp/clang-full.json
cd formal/lean
lake build
lake env lean --run ClangOptionsExport.lean | diff -u ../fixtures/clang_options.csv -
```

The JSON receipts include the local help inventory, arguments, witnesses,
SHA-256 digests and typed findings. Compare receipts on the same toolchain
and host. The verifier recomputes the counts and projection without running
the checker. Rebuilding independently tests the measurements themselves.
The existing compiler matrix runs the short schedule on affected PRs and
adds the full comparison on scheduled and manual runs.

## What changes

[The model](model/clang_abi.py) defines both sides of every switch, including
inverses, dependent flags and the order of macro operations.

| Pair | Driver settings under test | Independent observations |
|---|---|---|
| scalar | signed char, 80/64-bit long double | LLVM extension and parameter type |
| wide | 80/128-bit long double, AVX | LLVM scalar and 32-byte vector transport |
| simd | AVX-512F, short enums | 64-byte vector transport and enum size |
| packing | pack-struct 0/2, MS bit fields | two record sizes including the interaction |
| characters | short wchar, char8_t | array size and feature-gated export |
| object-model | clang-abi-compat latest/3.8, relative C++ vtables | integer versus pointer and vtable size |
| linkage | RTTI, hidden inlines | typeinfo and function lookup |
| tls | default/hidden visibility, emulated TLS | function and native TLS name lookup |
| runtime | exceptions, thread-safe statics | feature-gated exports |
| allocation | sized deallocation, aligned allocation | feature-gated exports |
| dispatch | x86-64-v3/base, C++20/17 | AVX2 and concepts gates |
| c-inline | GNU89 inline semantics, _GNU_SOURCE | inline emission and extension lookup |
| libstdcxx | _GLIBCXX_USE_CXX11_ABI, _GLIBCXX_DEBUG | real string and vector manglings |
| inline-storage | hidden inline statics, C++ exceptions | local static and feature-gated exports |
| local-storage | common symbols, PLT | IR linkage and lazy binding, stable API |
| local-stack | frame pointers, red zone | IR attributes, stable API |

A fixed C client uses `dlopen` and `dlsym` and calls only safe size queries.
Dynamic symbols cross-check lookup. For incompatible calls we inspect
compiler-emitted **definitions** in LLVM IR. The checker sees the public
declarations and stripped ELF. No client executes a mismatched call.
Feature-gated exports test APIs that conditionally expose an entry point.
Their removal depends on the header. Relative vtables shrink from 24 to 12
bytes here. The existing slot-count diagnostic uses size as a proxy and
does not establish that the number of virtual functions changed.

## Pre-build reduction

Each axis has four histories (baseline, variant, variant then baseline,
baseline then variant). The product gives 16 replacements per pair.
[Lean](../formal/lean/AbiLean/ClangOptions.lean) proves coverage and a lower
bound per pair, and a minimum of **69** across these distinct fixtures.
Each schedule additionally needs 16 released baselines.

* Fourteen pairs have four effective states each.
* The C inline pair needs six. An undone macro change can still lead to
  profile refusal under ADR-050.
* The libstdc++ pair needs seven. A cancelled dual ABI selector can also
  produce a compatible waiver under ADR-067 when comparison proceeds.

The Python test checks every projection against the exported Lean table.
The theorem about preserving observations assumes equal observations inside
each class. The lower bound for observations also requires different classes
to be distinguishable. The full replay tests both premises using the joint
tuple of compiler or loader evidence, binary digest and both checker results
(verdict, kinds and sorted findings with symbol, impact, field, values,
qualified name, affected symbols and contract relevance).
A verdict alone would merge the private controls. This minimum is specific
to these observations and histories. Changes to the toolchain, header,
policy or domains require a new exhaustive replay.

## Measured coverage

Debian Clang 19.1.7 on x86-64, 256 replacements. Both scans use the public
headers. The default scan keeps the fixture's starting standard and `-O2`
but lacks the driver overrides for each provider.

| Header parse | All expected subjects found | Partial | Missed | Clean controls | Profile refusals | Compatible waiver |
|---|---:|---:|---:|---:|---:|---:|
| Provider flags | 140 | 0 | 0 | 83 | 32 | 1 |
| Default flags | 104 | 8 | 56 | 88 | 0 | 0 |

These counts include repeated histories. Refusals include some cancelled
changes with identical ABI and receive no detection credit. Signed char
alone is a risk. A targeted result requires the expected kind, symbol and
impact for every changed axis. A partial result misses at least one.
The default scan can warn about an exported declaration hidden by the
starting feature gates. Both private control pairs require clean results.


## Recover header context from a compilation database

The standard-only scan misses 56 cases entirely and detects only part of
eight. They form 16 classes in six fixtures. [Lean](../formal/lean/AbiLean/ClangRecovery.lean)
proves that these representatives cover the modeled gaps and are minimal
for their distinct fixture and effective-option keys. The native replay
rebuilds six released baselines and 16 replacements, checks their digests
against the verified reference, and scans the public header with each
release's compile_commands.json. It recovers the full typed findings
from the explicit-flags reference for all 16 representatives. The report
identifies the subjects unavailable to the default scan. The same builds
also exercise the public `--build-info` path and check that it retains
the recovered header findings alongside any additional build findings.

    python -m abiforge.run.clang_abi_recovery /tmp/clang-full.json /tmp/clang-recovery.json --cc clang-19

The 64 histories are accounted for via the validated reference projection.
Recheck the model and replay when the compiler or fixture changes. A binary
and header alone do not establish the original compilation settings.

## Audit profile refusals with frozen imports

The profile guard refuses 32 histories. Ten representatives suffice for
their fixture and ordered-profile keys. The audit builds a frozen
executable for each of the two tested imports in each released library.
The executable holds an ELF relocation and resolves it at startup.
All imports resolve against the release. A replacement either satisfies the
relocation or yields an undefined-symbol diagnostic naming that import.
The import probe resolves symbols without calling them. Separate old
clients call the public functions only in the four histories where the
fixture returns to its released effective settings. They check the C
integer results and pass real std::string and std::vector objects to the
C++ provider and check its results.

    python -m abiforge.run.clang_abi_refusals /tmp/clang-full.json /tmp/clang-refusals.json --cc clang-19

The [Lean schedule](../formal/lean/AbiLean/ClangRefusals.lean) covers
all 32 guarded histories. For 28 histories at least one released import
cannot resolve. Four histories with a cancelled macro setting retain both
imports. A successful import probe establishes symbol availability for this
fixture. The L2 profile guard still applies to the comparison.

## Joint packing and width switches on three Linux ELF targets

The joint grid combines packing, enum width and wchar width for one
by-value C aggregate. Each axis has four ordered histories on x86-64,
AArch64 and i386, for 192 profiles. The [Lean projection](../formal/lean/AbiLean/ClangJointABI.lean)
selects 24 configurations and proves the lower bound when the target and
observed layout distinguish the keys. Lean counts 21 representatives with
changed settings and three controls. The full replay checks the partition
against LLVM layout and caller/callee transport, stripped ELF digests and
the L2 results under three ways of supplying header context.

On x86-64, packing alone passes and returns the aggregate in memory.
With both narrow widths it fits into a register. On AArch64, several
layouts share the released register signature. The frozen client checks
both layout and transport before it runs. It executes the transformation
with every equivalent replacement, on AArch64 and i386 through QEMU.
In the recorded run, L2 with provider flags found all 168 changed profiles.
The 24 equivalent profiles passed the client. The default scan reported
no change for the 168 changed profiles. The public dump path reading each
build's `compile_commands.json` recovered all 168, with the same findings
and exact diagnostic text as the explicit-flags path.

    python -m abiforge.run.clang_joint_abi /tmp/joint-short.json
    python -m abiforge.run.clang_joint_abi /tmp/joint-full.json --full

Use Clang 19 and LLD 19 on Linux x86-64. Put qemu-aarch64 and qemu-i386
on PATH to execute the cross-target clients. The compiled and L2 observations
also run without the emulators.
The compiler matrix runs the compact schedule with both emulators on
affected pull requests and checks it against the full schedule on weekly
and manual runs.

## Directed upgrades of zlib and liblzma

Use each release's matching public headers and shared library. The harness
compiles two translation units against the starting public header and
checks the client's dynamic imports before replaying it against both
libraries. Each target has two compiler profiles. On x86-64 these are
Clang at -O2 and GCC at -O0. On AArch64 both are Clang profiles, and the
frozen clients run under QEMU.

| Release pair | Tested contracts | Verified imports | L2 upgrade | L2 downgrade |
|---|---|---:|---|---|
| zlib 1.2.13 and 1.3.1 | Stream and flush, bad stream size, buffer, gzip file access, checksum composition | 23 | COMPATIBLE | API_BREAK |
| liblzma 5.4.1 and 5.8.1 | XZ stream, buffer, memory and output limits, filter properties, incremental checksums | 14 | COMPATIBLE | BREAKING |

All five checks per library passed for the common API on both targets and
in both directions. This gives 16 frozen clients, 32 executions, and 160
runtime checks. The zlib downgrade decreases public version macro values.
The liblzma downgrade removes symbols and ELF version nodes. In a separate
control on both targets, a frozen client using the new
lzma_mt_block_size@XZ_5.6.0 function completes on 5.8.1 and the 5.4.1 loader
rejects its required version. The report checks that L2 identifies the
lost function and version node.

On AArch64, readelf confirms the presence of BTI and PAC in the newer
release of each library and their absence in the older one. The harness
checks the L2 GNU property finding against those notes in both directions.

    python -m abiforge.run.zlib_upgrade /tmp/zlib-upgrade.json \
      --old-header /path/to/old/include/zlib.h --old-library /path/to/old/lib/libz.so.1 \
      --new-header /path/to/new/include/zlib.h --new-library /path/to/new/lib/libz.so.1

    python -m abiforge.run.lzma_upgrade /tmp/xz-upgrade-aarch64.json \
      --target aarch64-linux-gnu --sysroot /path/to/sysroot \
      --old-header /path/to/old/include/lzma.h --old-library /path/to/old/lib/liblzma.so.5 \
      --new-header /path/to/new/include/lzma.h --new-library /path/to/new/lib/liblzma.so.5

Swap the two release inputs to test the downgrade. For AArch64 use Clang 19,
LLD 19 and qemu-aarch64. The tested sysroot has Debian AArch64 glibc 2.41
headers and libraries plus GCC 14 startup files. Its lib directory exposes
ld-linux-aarch64.so.1. The GCC toolchain prefix defaults to the sysroot's
usr directory and can be set with the gcc-toolchain option.

## Driver inventory and limits

The 32 axes use 64 distinct argument tokens including opposites. Of these,
47 match literal or parameterized help entries. The existing routing rules
identify 91 candidate spellings on this installation. The campaign executes
a value of 35 of those spellings. The JSON lists the 56 still pending,
including layout randomization, LTO, other targets and include selection.
The candidate list is a review queue, not a complete enumeration of ABI
effects. [Ten separate driver checks](run/clang_abi_limits.py) require a
specific rejection or warning under `-Werror` after a successful control
compile. They earn no coverage credit. Neither the schedule nor these counts
cover arbitrary flag combinations, other compilers, or all C and C++ APIs.
