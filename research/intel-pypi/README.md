# Intel wheels on PyPI

## Reproduction

The project census is the union of [IntelAutomationEngineering] and
[sat-bot] on PyPI. For each expanded Python, ABI and platform tag, the
matrix keeps the two newest stable releases with non-yanked wheels and
records PyPI URLs and SHA-256 hashes. A project with no such pair remains
in the matrix. This definition includes projects with universal wheels and
allows separate Linux and Windows campaigns.

```sh
python -m abiforge.run.pypi_wheel_matrix \
  --profile IntelAutomationEngineering --profile sat-bot --out work/intel/matrix.json
python -m abiforge.run.pypi_constraint_plan work/intel/matrix.json \
  --out work/intel/constraint-plan.jsonl --scan
```

The constraint plan retains the exact wheel artifacts, shared tags, and
header acquisition statuses. It reads ZIP metadata using PyPI byte ranges
and reads changed header content with `--scan`. Pass `--wheel-dir` to reuse
local wheels, which the planner verifies against the matrix SHA-256.
Replay the original releases after new versions appear on PyPI with
`python -m abiforge.run.pypi_constraint_plan --recorded-pairs research/intel-pypi/constraint-campaign.jsonl.gz --out work/intel/constraint-plan.jsonl --scan`.
In the replay of all 587 pairs this conservative selector marked 49 pairs
for compiler checks. This count includes changed files that still contain
unchanged assertions or requires-clauses.

Summarize the recorded coverage by wheel pair with
`python research/intel-pypi/summarize_campaign.py research/intel-pypi/constraint-campaign.jsonl.gz`.
The summary tracks completed AST scopes, exact preprocessed-input reuse,
and AST evidence in reconstructed include layouts. The latter has its
own count because the wheel's shipped layout still fails. Inventory-only
results stay outside these counts. Hosts and devices must both have
completed evidence when the ledger records a SYCL scope.
For an unresolved wheel pair, `pending_pairs` includes the recorded
coverage and missing headers for each frontend that has a scope.
The summary rejects an AST scope if its counts disagree with its
header lists or if a header appears as both covered and pending.
Use `--require-accounted` to gate on a nonempty ledger with no unresolved
pairs. The JSON summary is still written when the gate fails.
The AbiForge matrices workflow runs this gate with `--expected-pairs 587`
for the recorded campaign. Running the gate requires only Python.
Among pairs without complete AST evidence or exact input reuse, the
summary also counts the ones whose changed headers are all accounted for
by recorded AST evidence or diagnosed external dependencies. A blocked
SYCL pair requires accounting for both frontends.

| Outcome for changed-header pairs | Pairs |
| --- | ---: |
| Complete compiler AST scope | 111 |
| Exact preprocessed input equivalence in the recorded configuration | 5 |
| Complete AST scope with a reconstructed include layout | 2 |
| Diagnosed external dependency blocks the required scope | 2 |
| Total | 120 |

The other 467 pairs comprise 429 without header members and 38 with
identical header inventory metadata. The coverage gate accounts for all
587 pairs.

Run a candidate compiler pass for one platform and frontend at a time.
For example, a legacy DPC++ host pass over the shared dpctl indexer header
can be replayed with the same cross-release sysroot:

```sh
python -m abiforge.run.pypi_constraint_probe work/intel/constraint-plan.jsonl \
  --platform manylinux2014_x86_64 --project dpctl \
  --header dpctl/tensor/libtensor/include/utils/strided_iters.hpp \
  --compiler "$DPCPP_2024" --frontend host --legacy-sycl-host \
  --compiler-option="--sysroot=$DEBIAN12_SYSROOT" --compiler-option=-nostdinc++ \
  --compiler-option=-isystem --compiler-option="$DEBIAN12_SYSROOT/usr/include/c++/12" \
  --compiler-option=-isystem \
  --compiler-option="$DEBIAN12_SYSROOT/usr/include/x86_64-linux-gnu/c++/12" \
  --out work/intel/dpctl-host-probes
```

Use `--frontend device` without `--legacy-sycl-host` for the SYCL device pass
or `--frontend cpu` with Clang. Repeat `--compiler-option` for target and
feature flags, `--include` for dependency directories, and `--wheel-include`
for directories relative to each wheel. `--old-compiler-option` and
`--new-compiler-option` append release-specific options for syntax probes,
client compilations and AST snapshots. Concrete Linux, Windows, and
macOS architecture tags select their Clang targets automatically. Use
`--compiler-option=--target=TRIPLE` to choose another explicit target.
A run writes a receipt for every
selected pair, with compiler input, exit status and diagnostics for each
attempted header. The probes establish syntax acceptance for the selected
frontend. Use the ABI comparison and a frozen client for the effect of a
constraint change.
`pairs/<pair-id>/receipt.json` records completed syntax checks before the
AST work starts. It updates atomically as each AST batch resolves, with
the completed evidence and pending entries. Pass that file to the summary
command's `--receipt` option to recover the accumulated evidence from a
running or interrupted pair. Completed campaigns also write the pair
results to `receipts.jsonl`.
Add `--compare-constraints` to group the headers accepted on both sides
into AST snapshots and write an abicheck report for each pair. The receipt
records the exact compared entries, the excluded entries, and abicheck's
header assurance. A zero count applies to the recorded comparison scope.
Each grouped snapshot writes compiler scratch files and the AST cache to a
temporary directory that the runner removes after the dump, including on
timeout. The snapshots, diagnostics and comparison reports remain in the
output directory. Use `--comparison-timeout` to give the grouped AST dumps,
their Clang subprocesses, and the comparison a larger budget while
keeping `--timeout` for individual compiler probes. Direct abicheck
invocations can set `ABICHECK_CLANG_AST_TIMEOUT_SECONDS`.
Use `--split-failed-batches` when headers compile independently but a
grouped capture fails, drops headers, or runs out of time. The original
batch receipt stays beside its diagnostics, while smaller retry groups
get their own directories. The pair's coverage counts completed
comparisons and captures from the resulting groups.
Use `--comparison-batch-size` to limit the number of headers in each AST
comparison. Each completed batch writes `batch-NNNN/receipt.json` beside
its report and diagnostics. The pair receipt lists all batch outcomes,
including when only some batches complete. A fresh output directory
keeps runs with different compiler profiles or batch sizes separate.
C++ module interfaces are compiled as main sources and each gets a
standalone snapshot batch. Comparisons with just one batch write their
checkpoint directly beside the report.
Use `--record-dependencies` to keep the compiler's make-style dependency
file and the wheel-relative entries it names for each successful AST
capture. This supports tracing declarations reached through includes.
Add `--constraint-report-only` to run the L2 constraint detector on the
Clang header snapshots and keep a compact report without an overall ABI
verdict. This mode captures the constraint table and extraction provenance
directly from the usual header AST and public-header scope. It skips
unrelated declaration tables, supplemental ABI probes, record-layout
enrichment, and AST cache publication from the temporary wheel trees.
For a single-document AST, the runner releases the raw compiler dump
as soon as the complete compact copy is ready.
The receipt records missing or incompatible constraint tables as
incomplete evidence and names any headers dropped during AST capture.
The compact report also lists declarations with constraints that only
appear in one AST table, along with their predicates.
Use `--capture-one-sided-constraints` for added or removed headers.
The probe checks both wheel trees and writes the compiler-extracted table
for the release where the header is present and compiles. Each capture
has its own receipt under `one-sided/` and uses the selected batch size.
The table covers the entry translation unit and can include declarations
from its includes and forced preincludes.
Constraint-only runs write `constraint_coverage` in every pair receipt.
It lists the selection mode, the entries with completed AST evidence, and
the entries still pending for that compiler frontend. Use `--all-changed`
with both constraint options to account for every changed header in the
plan. Documentation, format configuration, and Fortran files remain in
the wheel inventory and appear under `non_cxx_include_entries` when
changed. Extensionless C++ headers and module interfaces remain eligible
for AST capture. An entry enters the coverage count only after its comparison or
one-sided capture completes. Compiler errors and unavailable inventories
remain in the pair receipt with their diagnostics.
Add `--require-complete` to return exit 1 when a selected scope has
incomplete evidence, wheel inventory is unavailable, or no pairs match.
This check requires `--constraint-report-only` and an explicit selection
through `--all-changed` or `--header`. With `--all-changed`, a pair with
no changed header members requires no AST work. The check writes its
receipts even when it returns exit 1.
To retry a pair, take the entries in `constraint_coverage.pending`, pass
each as `--header`, and reuse that pair's compiler and dependency options.
Use a fresh output directory to retain both receipts.
For retries spanning multiple wheel pairs, pass the summary JSONL through
`--retry-from` with the original plan. That option selects the pending
headers by both wheel filenames and hashes. Run it for the same platform,
target, frontend, language, and standard. Reuse the dependency and feature
options for the scope and combine the original and retry receipts to
measure coverage. If every pair in the summary is already complete,
`--retry-from` exits successfully without invoking the compiler.
Combine receipts from retries with `pypi_constraint_summary`. Provide only
the runs for the dependency and feature profiles being verified. The command
checks the pinned wheel filenames and hashes, frontend, target, language,
and standard before counting completed AST evidence. Its JSONL names the
receipt for every covered entry and reports compiler or AST diagnostics for
pending entries. Pairs without changed headers or without header members
have inventory statuses and zero AST coverage. A pair whose changed
include-tree entries are all documentation, configuration, or Fortran
gets `no_cxx_entries`.

```sh
python -m abiforge.run.pypi_constraint_summary work/intel/constraint-plan.jsonl \
  --platform manylinux_2_28_x86_64 --target x86_64-unknown-linux-gnu \
  --frontend host --project dpnp --standard c++20 \
  --receipt work/intel/dpnp-host-probes/receipts.jsonl \
  --receipt work/intel/dpnp-host-retries/receipts.jsonl \
  --out work/intel/dpnp-host-coverage.jsonl
```

Repeat the summary for the device frontend. Use `--require-complete` to fail
when any pair in the selected platform and project scope remains pending.
For a single loaded wheel pair, supply its plan as the first argument.

Syntax probes include the selected header from a translation unit so
`#pragma once` works with umbrella preincludes. Clang selects its own
builtin resource headers.
Repeat `--consumer` to compile standalone clients with the same frontend,
options, and include roots for both wheels, including when a selected
header exists in only one release.
Pass `--all-changed` to compile changed members outside the lexical
selection or `--header` to probe a specific entry point whose behavior
could change through its includes or macros.

The campaign compares downloaded wheels without installing them. Its two
inventories list every file with the wheel member name, content hash, size,
and content or path category. The wheel's version-bearing install-scheme
and metadata directory names are normalized for comparison. File changes
and the header source diff show where to investigate. ABI conclusions come from the compiler,
abicheck findings, and independent checks such as GNU readelf.

```sh
python -m abiforge.run.pypi_wheel_coverage "$TBB_OLD" "$TBB_NEW" \
  --out work/intel/tbb --native --elf-export .data/data/lib/libtbb.so.12

python -m abiforge.run.pypi_wheel_coverage "$MKL_OLD" "$MKL_NEW" \
  --out work/intel/mkl --clang clang++ --header .data/data/include/mkl.h

python -m abiforge.run.pypi_wheel_coverage "$SYCL_MKL_OLD" "$SYCL_MKL_NEW" \
  --out work/intel/sycl-mkl --dpcpp dpcpp --header .data/data/include/oneapi/mkl.hpp \
  --old-header-wheel "$MKL_OLD" --new-header-wheel "$MKL_NEW"
```

`--native` uses the abicheck release workflow. `--native-member` uses
the single-member workflow for individual objects, linkable libraries and
archives. `--elf-export` independently accounts for removed link names.
`--header` selects an entry point and resolves its includes. Run CPU
headers with Clang. Select the C frontend with `--language c`.
Repeat `--compiler-option` to use the same target, sysroot, feature
definition, or forced include in AST extraction and the compiler witnesses.
The DPC++ lane separately invokes the SYCL host
and device frontends and saves preprocessor macro diffs. Add `--consumer`
to compile the same client against both releases and record acceptance
and diagnostics. Companion include wheels can differ by release. For selected bitcode members, `--llvm-dis`
saves a textual IR diff alongside the checker report. Point
`ABICHECK_LLVM_LIBRARY` at a libLLVM version that can read the shipped IR.
The receipt records which checks ran and their individual results.

## First observations

The census found 102 projects, 95 with a stable pair on some common tag,
89 with such a Linux x86-64 pair and 79 with such a Windows x86-64 pair.
The platform counts overlap. The projects without a same-tag pair were
`dal`, `dal-devel`, `dal-gpu`, `dal-include`, `dal-static`, `ocloc`
and `scikit-ipp`. The executed checks used Linux x86-64,
Clang 19.1.7 and Intel LLVM DPC++ 7.2.0.

- oneTBB 2023.1.0 to 2023.2.0 had six library matches in the binary
  release report. GNU readelf found zero removed link names from
  `libtbb.so.12`. The checker reported a DWARF size change of 3264 to
  3392 bits for `tbb::detail::r1::arena_base` and a new
  `madvise@GLIBC_2.2.5` import. The name check and the layout finding
  answer different compatibility questions.
- mkl-include 2026.2.1 to 2026.2.2 had byte-identical header trees and
  two metadata changes. Clang analysis of `mkl.h` agreed on no change.
- ipp-include 2026.1.0 to 2026.1.1 produced no change findings for
  `ipp.h` under Clang C11. Standalone `ipp/ippbase.h` did not parse
  in either version because it relies on the float-type macros set by
  `ippdefs.h`.
- intel-sycl-rt 2026.2.0 to 2026.2.1 had 34 file changes. These included
  17 LLVM bitcode files, nine ELF files, six files in the include tree,
  and two metadata files. The wheel binary comparison matched five
  libraries and returned `COMPATIBLE_WITH_RISK`. The new
  `reduGetMaxNumWorkGroupsForRange` declaration in `reduction.hpp`
  matched a new export in both `libsycl` and `libsycl-preview`.
  All 17 changed bitcode
  modules had an `UNCONFIRMED` verdict with zero ABI findings. LLVM 23
  disassembly isolated changes to the compiler identification metadata
  in five modules and to both it and the values of `sycl-module-id` in
  the remaining twelve. Device linking and execution were not exercised.
  For `sycl/version.hpp`, the AST comparison had no findings in either
  DPC++ pass. The macro diff reported `__SYCL_COMPILER_VERSION`
  changing from 20260930 to 20261118 in both passes.
- The same Intel SYCL release widened the accepted template values in
  `maximum_registers_properties.hpp`. Instantiating
  `PropertyMetaInfo<maximum_registers_key::value_t<N>>` and reading its
  `value` compiled with 128 on both releases and with 192 only on
  2026.2.1. Both rejected 193 and reported `Unsupported maximum registers`.
  DPC++ host and device agreed on all three inputs. The checker now reports
  `static_assert_changed` with both predicate spellings.
- onemkl-sycl-include 2026.2.1 to 2026.2.2 had byte-identical header
  trees. Parsing `oneapi/mkl.hpp` exposed a dependency on `mkl.h` from
  the separate mkl-include wheel. With the corresponding dependency for
  each side, both DPC++ passes completed and reported `NO_CHANGE` with
  partial assurance and private-header diagnostics.

To reproduce the register limit comparison, select
`maximum_registers_properties.hpp` and pass each frozen client with
`--consumer`. On Linux x86-64, both DPC++ passes for `intel-sycl-rt`
2026.2.0 to 2026.2.1 observed six changed headers and the new allowance
for 192 registers. Both versions accept 128 and reject 193.
[128](clients/intel-sycl/maximum-registers-128.cpp) ·
[192](clients/intel-sycl/maximum-registers-192.cpp) ·
[193](clients/intel-sycl/maximum-registers-193.cpp)

Run the same compiler-and-checker workflow on generated narrowing,
widening, and unchanged controls for static assertions and requires-clauses.
The controls also exercise partial specializations, constrained members
of class templates, overloaded templates, and requires-expressions. Two
cases replace the dependent trait used by an assertion or a requires-clause.
Two more replace the trait through a one-token object-like macro.
Each case compiles the same clients with inputs 128, 192, and 193 against
both releases. Input 128 is accepted in both. Input 192 changes acceptance
in the widening and tightening cases and is accepted in both for the
message-only control. Input 193 is rejected in both, except in the overload
case where an unchanged overload accepts it.

```sh
python -m abiforge.run.template_acceptance work/intel/template-acceptance \
  --clang clang++ --dpcpp dpcpp
```

Repeat `--case` to replay an individual fixture across the configured
frontends. Each completed fixture writes its own `receipt.json`. The
top-level receipt is written after the selected matrix completes.
All 11 fixtures passed on Clang CPU, DPC++ host and DPC++ device.
For both macro-trait fixtures, the detected assertion and requires
changes agree with the three clients in each frontend.

The oneDAL 2026.1.0 to 2026.2.0 check also observed a new dependent
assertion in the generic `make_communicator<Backend>(std::int64_t)`
overload. The predicate `!std::is_same_v<Backend, Backend>` rejects
instantiation of that generic definition. The ordinary and data-parallel
preprocessor configurations can expose different overloads.

### Native Windows replay

The Windows replay uses the installed Visual Studio x64 toolset and Windows
SDK on a Windows runner. For SYCL it uses the upstream Intel LLVM
7.2.0 Windows release archive, pinned by its SHA-256 in the workflow, and
runs host and device captures separately. The native Clang driver handles
the CPU C11, C++17 and C++20 scopes. The workflow records the installed
toolset, SDK version, compiler version, and dependency-wheel hashes.

From an x64 Visual Studio developer shell, install abicheck and run the
following command with the DPC++ binary from that pinned archive.

```powershell
$env:PYTHONPATH = (Get-Location).Path
python research/intel-pypi/windows_replay.py dpctl-312 --out work/intel/windows --clang clang++ --dpcpp C:\tools\intel-llvm\bin\clang++.exe
```

The workflow lists the available replay groups. The native runs completed
32 of the 34 previously blocked pairs. The default selection also runs
the dedicated oneDPL FPGA group with a SHA-256-pinned Windows DPC++ nightly
from 2024-02-15, using `-fintelfpga` and `-DONEDPL_FPGA_DEVICE=1`.
That run fills the final FPGA header scope for oneDPL 2022.13.0 to
2022.14.0, bringing both the host and device AST counts to 51 of 51.
Apply the regular `sycl-libraries` evidence before the targeted FPGA
evidence. Each group writes
`evidence.json` with complete and pending header entries, the compiler
diagnostics, and hashes of the underlying receipts. The workflow publishes
these machine results as artifacts. Apply the artifact with
`python research/intel-pypi/apply_windows_replay.py path/to/evidence.json`
and use `--workflow-job` to record the job URL alongside the artifact
digest. Check the updated ledger with the summary command. The previous
Windows blocker scopes remain in the ledger as the input to future
replays.

The modified-libfabric Windows wheels omit `sys/uio.h`. The replay supplies
the upstream OFIWG Windows header pinned in the driver. This header has
the same content in upstream libfabric 2.6.0 and 2.7.0. The replay checks
`rdma/fabric.h` in C11 and C++20 using that include.

The DPNP 0.18.1 generator table requires the macro that its shipped
`dpnp_iface.hpp` defines immediately before including the table. The
driver copies that exact definition into a generated preinclude and
records the digests of its source and the preinclude. The driver keeps
the oneTBB module interface as its own translation unit so `module;`
stays at the start.

The oneDAL replays capture 321 changed headers with Clang C++20 and
40 changed oneAPI headers in each DPC++ frontend. The follow-up captures
use `daal.h` for legacy internal declarations, Apache Arrow 19.0.1 for
the Arrow numeric table, and the dlfcn-win32 1.4.2 header with Intel MPI
for the communicator declarations. The communicator's
`dlopen("libmpi.so", ...)` call falls outside the compile-time scope.

The Windows Intel NumPy 1.14.3 wheels for CPython 2.7 and 3.6 omit their
generated `numpyconfig.h` and `_numpyconfig.h`. With MSVC and the Windows
SDK available, Clang captures four of thirteen changed C/C++ entries per
tag in each language mode and diagnoses missing `numpyconfig.h` for the
other nine.
The public NumPy wheel and Anaconda's MKL-enabled NumPy 1.14.3 builds
come from different builds. The Anaconda packages also contain different
`npy_common.h` and `multiarray` extension files. The replay leaves those
entries blocked on the original Intel Windows configuration.

### Constraint census across wheel pairs

`constraint-campaign.jsonl.gz` holds a compressed JSON Lines record for each of the 587 unique
artifact pairs from the stable same-tag matrix. The census read ZIP member
names, uncompressed sizes, and CRCs for 1,067 wheels. It found 429 pairs
without header members, 38 pairs with identical header metadata, and 120
pairs with changed header metadata. A lexical scan of the changed headers
identified 33 pairs with candidate changes in assertion or requires
spellings. The scan is an entry-point selector. Coverage of macro
expansions and target-dependent conditions comes from the compiler runs
recorded in each row.

The candidate runs used Clang 19.1.7 for CPU and DPC++ 7.2.0 for SYCL host
and device. Byte-identical header trees can share a compiler invocation
when they use the same target and frontend. The receipt distinguishes
one-sided headers, rejected translation units, and completed checker
reports. Some oneDPL internal headers compiled after preincluding
`oneapi/dpl/execution` and `oneapi/dpl/algorithm`. The real Intel SYCL
register control uses a client translation unit and its expected old/new
exits are recorded separately.

The candidate sweep ran 464 distinct compiler inputs. After retrying
available include contexts, 188 compiled and 276 were rejected. Nineteen
checker comparisons completed across eight wheel pairs. Retrying oneDPL
2022.13.0 to 2022.14.0 with a 300-second budget per step completed both
DPC++ captures. Each report found 17 added and nine removed static
assertions in the selected declarations. These include assertions attached
to replaced internal overloads. A frozen client calling public
`oneapi::dpl::rotate_copy` with the `seq` policy and integer pointers
compiled against both releases in both frontends. The separate Intel SYCL
register check compared one more wheel pair in two frontend contexts. A checker
verdict in the receipt covers the selected header scope and can include
findings unrelated to assertions or constraints.

The follow-up oneDPL runs compared 12 additional host entries and nine
additional device entries, bringing the observed scopes to 22 and 19
entries respectively. Two additional
observations come from instantiations of the new private masked subgroup
scan. Its assertion requires an initial value for an exclusive scan.
The reports also include assertions reached through transitive includes,
so their finding counts overlap.
For `parallel_backend_tbb.h`, the recorded host and device contexts use
the oneTBB 2023.2.0 development wheel. The resulting findings also appear
in the earlier oneDPL reports for their respective frontends.
Both frontends also compared `radix_sort_submitters.h` with
`radix_sort_utils.h` preincluded after `oneapi/dpl/execution` and
`oneapi/dpl/algorithm`. All 28 assertions in each report were already
observed in the broader comparison for that frontend.

The oneDPL FPGA header also compiled in host and FPGA device modes for
both wheel versions. That pass used the historical DPC++ nightly with
`-fintelfpga` and `ONEDPL_FPGA_DEVICE=1`. DPC++ 7.2.0 rejects the FPGA
driver options because support was removed.
The historical frontend completed the FPGA AST comparison in both modes.
With these prerequisite runs, the ledger covers all 51 changed headers
for the Linux wheel pair in both DPC++ frontends.
Under the Linux profile with both public preincludes,
`_ONEDPL_CPP20_RANGES_PRESENT` evaluates to true in both releases
and both frontends.

For Linux oneDAL 2026.1 to 2026.2, Clang found a new dependent
`static_assert` on `spmd::make_communicator(std::int64_t)`. The explicit
MPI specialization accepts the numeric handle in 2026.2. An unsupported
backend triggers the assertion, and the default MPI overload compiles
against both releases. The frozen clients use Intel MPI headers
2021.13.1 for both releases and check compilation.
The DPC++ host and device passes found the same guard on the new overload
that also accepts a SYCL queue. A supported numeric-handle call compiles
only in 2026.2, an unsupported backend reaches the new assertion, and the
default queue overload compiles on both releases.
The 2026.2 wheel introduces HDBSCAN. Its descriptor checks the scalar,
method, and task at instantiation. The descriptor client uses
`-DONEDAL_PROBE_HDBSCAN_FLOAT` for a supported scalar and
`-DONEDAL_PROBE_HDBSCAN_INT` to trigger `is_valid_float_v<int>`. The
2026.1 wheel has no HDBSCAN header. With neither define, the same client
instantiates the existing DBSCAN descriptor as the control. All three
cases were checked against both wheels with Clang CPU, DPC++ host,
and DPC++ device. The DPC++ runs enable `ONEDAL_DATA_PARALLEL`.
[HDBSCAN descriptor client](clients/daal/hdbscan-descriptor.cpp)

For the Linux data-parallel replay, the ledger also compares findings
from host and device batches with identical header lists. It keeps the
batch receipt hashes and any frontend-specific findings. The
`unique_common_findings` list counts each matching declaration and
predicate change once across those batches. On the 41 headers present
in both Linux wheels, host and device found the same ten additions to
the assertion inventory, including the versioned HDBSCAN declarations
and the numeric-handle communicator overloads. The six new headers are
captured separately from the shared-header comparisons.
For the four HDBSCAN headers captured together, host and device produced
byte-identical constraint tables with 1,188 entries from the headers and
their transitive includes. The remaining pair of new headers,
`hdbscan/detail/compute_ops.hpp` and `table/detail/csr_utils.hpp`, also
produced byte-identical tables with 1,104 entries. The Linux comparison
covers all 47 changed headers in Clang CPU, DPC++ host, and DPC++ device.

[Numeric MPI handle](clients/daal/numeric-mpi-communicator.cpp) ·
[Unsupported backend](clients/daal/unsupported-numeric-communicator.cpp) ·
[Default MPI overload](clients/daal/default-mpi-communicator.cpp)

For dpctl 0.15.0 to 0.16.0, the matched `strided_iters.hpp` header
yielded `NO_CHANGE` under Clang 19.1.7 CPU and in both DPC++ frontends.
Both releases accepted `CIndexer_vector<int>` and rejected the
`unsigned` and `double` instantiations. DPC++ used the Intel LLVM
[2024-02-15 nightly][dpcpp-2024] and Debian 12 glibc 2.36 and libstdc++ 12.
The replay also accepted all 45 one-sided old elementwise headers in both
SYCL frontends. Those probes used the wheel's `common.hpp` prerequisite,
CPython 3.12 development headers, and pybind11 2.13.6. Two host jobs needed
the larger retry budget. The one-sided receipts document syntax acceptance
in the release that ships those headers.

The Windows SDK `Microsoft.Windows.SDK.CPP` 10.0.26100.3916 was available
from [NuGet][windows-sdk]. Clang targeting `x86_64-pc-windows-msvc` still
requires the MSVC include tree. SDK smoke probes reached `windows.h`
and UCRT `stdio.h`, which depend on `excpt.h` and `vcruntime.h` from
that toolchain. The Visual Studio channel blocked retrieval of the
remaining headers.

For DPNP 0.20.0 to 0.21.0 on Windows x86-64, both DPC++ frontends
captured the added `usm_ndarray_constants.h` using the SDK for each of
the five CPython variants. The CPython 3.12 representative reached
missing standard-library headers including
`<complex>`, `<cstddef>`, `<algorithm>`, and `<cmath>`. Four entries
needed Python or dpctl headers first. With CPython 3.12.10, pybind11
2.13.6, and the release-specific Windows dpctl headers, all six
applicable compilations of these entries reached missing `vcruntime.h`.
The five Windows CPython variants have matching header trees within each
release. Their ledger rows reference the SDK-only diagnostics for that
profile.
Microsoft's open-source STL from `vs-2022-17.14` supplies the C++
headers in the SDK-only diagnostics. Combining `stl/inc` with the
Windows SDK moves all four compiler smoke tests to the missing
`vcruntime.h` dependency. With `oneapi/tbb.h` preincluded, all 18
applicable header compilations for the Windows oneTBB pair hit that
same dependency. The ledger records the STL revision and archive digest.
For Windows oneDPL, the standalone host and device AST invocations succeeded
for two private ranges headers. Preprocessing both releases showed
that `_ONEDPL_CPP20_RANGES_PRESENT` was undefined and both headers
expanded to whitespace. With `oneapi/dpl/execution` and
`oneapi/dpl/algorithm` preincluded, both releases failed at
`vcruntime.h` for those two headers and the two other private entries
that failed context-free syntax checks without a missing-header
diagnostic. That compiler profile reproduces the dependency in both
DPC++ frontends.
The removed DPNP `dpnp_iface_random.hpp` also reached `vcruntime.h` in
both frontends after preincluding `dpnp_iface.hpp`, which defines
`INP_DLLEXPORT` on Windows.
The `target_constraint_blockers` records cover all 51 changed Windows
oneDPL entries and 119 of the 120 changed DPNP entries in the completed
CPython profiles. Each blocked entry names the diagnostic receipt for
every release that ships that header. The DPNP receipts pin the Windows
configuration headers from CPython's `PC` and `Include` directories,
the pybind11 include tree, and the dpctl wheel used on each side.
For CPython 3.13.5's regular `cp313` ABI, copy `PC/pyconfig.h.in` to
`pyconfig.h` in an extra include directory. This is the
`_UpdatePyconfig` rule in `PCbuild/pythoncore.vcxproj` with
`DisableGil` off. Put that directory before the source include directories.

The initial Darwin header checks used Clang 19.1.7 with the Darwin and
libc++ headers in the
[`ziglang` 0.14.1 wheel][ziglang-0141] with separate macOS 10.15 and 11.0
x86-64 targets. All selected oneDAL headers compiled. oneTBB's two
private headers needed the public `concurrent_unordered_map.h` and
`flow_graph.h` entry points. The old oneDNN headers use `requires` as the
name of an `enable_if` alias, which C++20 rejects as a keyword. Both
oneDNN releases compiled in C++17. On the macOS 10.15 IOMP wheel pair,
abicheck recorded removal of the alias `requires` and addition of `req`
with the same `std::enable_if<B, bool>::type`. Frozen clients using each
alias compiled only in the corresponding release. A client referring
to `dnnl::graph::graph` compiled on both releases at both macOS targets.
These Darwin receipts capture the compiler results for the open-source
header tree.
On both macOS 10.15 and 11.0 targets, Clang C++17 also completed the
constraint sweep of all nine changed headers in each oneDNN IOMP and
TBB development wheel pair.

For the Linux oneDNN DPC++ wheel pair 2023.1.0 to 2023.2.0, Clang C++17
compared all nine changed headers. DPC++ host and device each compared
eight in C++20 and `dnnl_graph.hpp` in C++17. All three frontend profiles
accepted the old alias only in 2023.1.0, the new alias only in 2023.2.0,
and the graph control in both.
[Old alias](clients/onednn/old-alias.cpp) ·
[New alias](clients/onednn/new-alias.cpp) ·
[Graph control](clients/onednn/shared-graph.cpp)

For the Darwin probe, pass `-nostdinc` and add the libc++ include
directory from the Zig wheel, Clang's resource include directory, and
Zig's `libc/include/any-macos-any` in that order with `-isystem`.
The runs also used
`-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST`.

The legacy `intel-numpy` wheels need Darwin `pyconfig.h` from CPython
2.7.18 or 3.6.15. Configure the matching CPython source natively in a
separate build directory and run `make python` there to obtain the Linux
interpreter used by the cross-configuration. The patches below select the
Darwin release and architecture from the cross target. The 3.6.15 patch
also skips the ELF tool check for the Mach-O target.
[CPython 2.7.18 patch](toolchains/cpython-2.7.18-darwin-cross.patch) ·
[CPython 3.6.15 patch](toolchains/cpython-3.6.15-darwin-cross.patch)

Set `source`, `native_build`, `darwin_build`, `zig` and `patch_file` to
absolute paths. Run the following from the repository root.

```sh
mkdir -p "$darwin_build"
patch --batch --output "$source/configure-darwin-cross" "$source/configure" "$patch_file"
(
  cd "$darwin_build"
  env CC="$zig cc -target x86_64-macos.10.12" \
    PYTHON_FOR_BUILD="$native_build/python -S" PYTHONPATH="$source/Lib" \
    ac_cv_file__dev_ptmx=yes ac_cv_file__dev_ptc=no \
    sh "$source/configure-darwin-cross" --srcdir="$source" \
      --host=x86_64-apple-darwin16 --build=x86_64-linux-gnu \
      --enable-ipv6 --cache-file=configure.cache
)
```

Pass the Darwin build directory and the CPython source `Include` with
`--include`. Preinclude `Python.h` followed by `numpy/ndarraytypes.h`.
The C++20 profile also uses `-Wno-register`. Select the changed `.h`
entries from the wheel plan. The changed `multiarray_api.txt` is C API
documentation.
Clang compared all 12 changed headers for each CPython pair on
`x86_64-apple-macosx10.12` in C11 and C++20. All four reports had zero
constraint findings.
The C11 replay also completed for both pairs with the archived macOS
10.12 SDK. Pass `-isysroot` followed by the extracted `MacOSX10.12.sdk`
directory in place of the open-source system include flags. The ledger
records the archive digest. [macOS 10.12 SDK archive](https://github.com/phracker/MacOSX-SDKs/releases/tag/11.3)

For the i386 slice, Zig and LLVM's Mach-O linker did not link against
the macOS 10.12 SDK. The linker smoke test succeeded with ld64 253.9,
built from `cctools-port` revision `2f128d5d369b688f7a3e872254c2079b87733c0a`.
Apply the Linux build patch in that checkout and use Autoconf, Automake,
Libtool and Clang.
[cctools Linux patch](toolchains/cctools-i386-linux.patch)

```sh
cd cctools
./autogen.sh
CC=clang CXX=clang++ ./configure --target=i386-apple-darwin16
make -C libstuff
make -C ld64
```

The SDK's v2 text stubs need conversion for this linker. Run
`python research/intel-pypi/toolchains/convert_sdk_stubs.py SDK LINKER_SDK`
with PyYAML and a fresh destination. It copies the headers, keeps the
stub symbols and re-exports, and rewrites the linker stubs to v1.
For CPython's i386 cross-configuration, use `--host=i386-apple-darwin16`
and set `CC` to Clang with `--target=i386-apple-macosx10.12`,
`-isysroot LINKER_SDK`, `-fuse-ld` pointing to the custom linker, and
`-mlinker-version=253.9`. Set `CFLAGS="-O2 -g0"` for CPython 2.7.18
to keep its link probes from invoking `dsymutil`. Set
`ac_cv_have_long_long_format=yes` when configuring 2.7.18 for i386. Its
cross-configuration otherwise assumes that `printf` lacks `ll`, which
the SDK's `printf(3)` documents. Use the original SDK headers for the
wheel constraint comparisons.
The CPython 2.7 and 3.6 wheel replays each compared all 12 changed NumPy
headers on i386 in C11 and C++20, with zero constraint findings.

The conservative selector added 16 pairs to the compiler sweep. Their
first pass attempted 431 distinct inputs and recorded 174 accepted,
247 rejected, and 10 timed out. The input set included tentative
matches such as NumPy's C API documentation, whose receipts identify
them as prose. Dependency and language-mode retries are recorded on
the affected pair. Another 240 compiler inputs exercised the new header
candidates in pairs already selected by the original scan. That pass
recorded 59 accepted inputs, 173 rejected inputs, and eight timeouts.
On Linux, both dpctl 0.20.2 and 0.21.0 compiled all 50 selected headers
in DPC++ host and device modes after retrying with the wheel's
`common.hpp` and a larger timeout. The grouped dpctl checker reports
and both ISHMEM 1.5.2 to 1.6.0 reports list changes in the compared API.
All four reports have zero assertion and concept findings.
The subsequent ISHMEM sweep compared all seven changed headers in both
DPC++ frontends. `copy.h` uses `ishmem/err.h` and `ishmem/env_utils.h`
from upstream. Both files have the same Git blob IDs at v1.5.2 and
v1.6.1. `env_defs.h` uses the declaration expansion from
`env_utils.h`, passed as a [forced include](clients/ishmem/env-declarations.hpp).

The macOS 10.15 and 11.0 sweeps compared all 20 changed oneTBB headers
and completed the AST evidence for all 16 changed oneDAL headers. The old
oneDAL `detail/csr_accessor.hpp` needed a separate capture with
`oneapi/dal/table/csr.hpp` preincluded to supply the `csr_table` type.

DPNP 0.21.0 ships `utils/strided_iters.hpp` in its tensor include tree.
For the five Linux x86-64 Python wheel variants in the campaign, the
[signed index client](clients/dpnp/signed-index.cpp) compiled on 0.21.0
in both DPC++ passes. The [unsigned index client](clients/dpnp/unsigned-index.cpp)
reached the signedness assertion. On 0.20.0 both clients encountered a
missing header. The [existing USM array client](clients/dpnp/existing-usmarray.cpp)
compiled on both releases using the supplied Python 3.12 headers.
The latter check covers source acceptance of the declaration.
All 53 selected headers added by DPNP 0.21.0 compiled in both Linux DPC++
passes with the Python 3.12 include context. The host and device AST
captures each covered all 53 entries. For each entry and frontend, the
preprocessor produced byte-identical output with and without the Python
3.12 include directory, and its dependency list contained no CPython
headers. The five Linux
Python wheel variants have identical header trees for each release, so
their rows reference the same compiler evidence for these added headers.
The dependency audit of the remaining entries expanded this shared
evidence to 110 of the 120 changed headers in each DPC++ frontend.
For those entries, removing the CPython include directory preserved the
exact preprocessor output. The other ten entries use CPython, pybind11,
or dpctl headers under the recorded compiler profile. They comprise
two shared `_usmarray` headers and eight additions or removals.
The `CIndexer` assertions preserve both the
integral and signed requirements. Clang JSON uses the same opaque node
shape for the two dependent traits, so the extractor uses the available
source tokens to distinguish them.
For the CPython 3.12 Linux pair, both DPC++ frontends compared the two
changed shared `_usmarray` headers with zero constraint findings.
The Cython `_usmarray_api.h` entry needs `dpctl_sycl_types.h`.
Its replay uses dpctl 0.22.1 on the old side and 0.23.0 on the new side,
in line with the wheel metadata requirements.
The AST-only capture reproduced both saved `_usmarray_api.h` constraint
tables on both DPC++ frontends.
Both DPC++ frontends captured all 118 added or removed headers for this
wheel pair. Together with the two shared comparisons, this covers all 120
changed headers in the Linux CPython 3.12 wheels. The eight one-sided
entries share a replay profile with pybind11 2.13.6 and the
release-specific dpctl headers. The older backend
entries also needed `sys/types.h` and `dpnp_iface.hpp` preincluded. The
ledger identifies the exact entry and capture receipt for each header.
For the remaining Python tags, configure CPython 3.10.18, 3.11.13,
3.13.5, or 3.14.0 from source and pass both its `Include` directory and
the directory with the generated `pyconfig.h`. Use the dpctl wheels
for the same Python tag. The replay uses pybind11 2.13.6 for 3.10,
3.11, and 3.13 and pybind11 3.0.2 for 3.14.

For the historical dpctl 0.15.0 to 0.16.0 CPython 3.9 Linux wheels,
both DPC++ contexts compared `strided_iters.hpp` with zero constraint
findings. This replay uses the recorded DPC++ nightly and Debian 12
sysroot. A host replay with `--record-dependencies` preserved the depfile
digest and wheel-relative include list for each release.
The CPython-dependent entries use [CPython 3.9.23 source][cpython-3923],
an out-of-tree `./configure` to produce `pyconfig.h`, and the pybind11
2.13.6 wheel's `pybind11/include` directory. Pass both the CPython
`Include` directory and the directory with `pyconfig.h` using `--include`.
The Cython group also uses `--compiler-option=-include` and
`--compiler-option=dpctl_capi.h`.
The historical CPython 3.9 and 3.10 wheels have byte-identical header
trees in each release. The replay checks the preprocessed input of each
captured batch when swapping CPython include directories. Batches with
different inputs are replayed with the CPython 3.10 headers.
For those batches, use CPython 3.10.18 and the same pybind11 2.13.6
headers as the baseline. For the old-side elementwise entries that
require an include context, use
`--old-compiler-option=-include` and
`--old-compiler-option=kernels/elementwise_functions/common.hpp`.
The `subtract.hpp` retry also preincludes
`kernels/elementwise_functions/common_inplace.hpp` on the old side.
The 0.16.0 wheel omits that header. The old-side captures from both
frontends produced identical tables with 182 entries, including 44
under `dpctl::tensor::kernels::subtract`.
Keep these contexts in separate outputs when combining their receipts
with the standalone headers.
For the CPython 3.10 replay, host and device both completed the same
12 shared kernel and utility headers with zero constraint findings.
The host coverage combines the original and smaller retry batches.
Both frontends also completed the same 16 Cython headers in the
`dpctl_capi.h` context and reported zero constraint findings there.
Both frontends account for all 130 changed C/C++ headers in this pair.
For the remaining 71 one-sided headers, the device replay combines the
first batches from a sequential capture with three parallel tail groups.
The groups preserve the four-header AST batch boundaries on each release
side. The 19 host/device pairs of constraint
tables for these headers have identical SHA-256 digests. The ledger records
the receipt and table digests for each matched batch.

On Linux x86-64, the DPC++ host and device clients for dpctl 0.22.1 to
0.23.0 agree on the C interface changes. The old subgroup-progress call
compiles only on 0.22.1 and the new vendor-ID call only on 0.23.0. The
work-item-size function has the same callable type on both releases.
The 0.23.0 header changes its return annotation from `__dpctl_keep` to
`__dpctl_give`, which documents caller ownership. The frozen client checks
the callable type at compile time. Ownership and device behavior require
runtime evidence.
[Old subgroup progress](clients/dpctl/old-subgroup-progress.cpp) ·
[New vendor ID](clients/dpctl/new-vendor-id.cpp) ·
[Work-item sizes](clients/dpctl/unchanged-work-item-sizes.cpp)

The Cython-generated dpctl headers use `dpctl_capi.h` as their
compilation context. Supplying this umbrella restored the ten shared
changed headers in both DPC++ passes. The two old program headers
and two new compiler headers are recorded as one-sided entries.
The retried DPC++ comparisons of the other 29 jointly parsed changed
headers completed in both passes with zero constraint findings.
The current constraint-only replay also captured all four one-sided
Cython headers with the same umbrella. Their header trees match byte
for byte across the five Linux Python tags, but the corresponding
preprocessed Cython batches differ when compiled against the other
CPython versions. The replay compiles those batches against each
version's configured headers.
For Windows x86-64, Clang compared nine changed dpctl C interface
headers with Windows SDK 10.0.26100.0. Most excluded headers reach
`vcruntime.h`, which is part of the MSVC toolset.
The dpctl 0.22.1 to 0.23.0 CPython 3.12 replay also completed nine
header comparisons in each DPC++ frontend. With Microsoft STL 17.14
and the Windows SDK, both frontends reached `vcruntime.h` for all
35 remaining entries. The Cython group used `dpctl_capi.h` as a preinclude.
The same result was reproduced for all five CPython wheel tags from
3.10 through 3.14, using each tag's own CPython Windows configuration
headers.
For the older Windows dpctl 0.20.2 to 0.21.0 pair, the CPython 3.9
profile compared one header in both DPC++ frontends and reproduced
`vcruntime.h` failures for the remaining 112.
The Linux wheel pair for the same releases already has paired AST
evidence for 50 entries. The residual plan contains 14 Cython entries and
49 other headers. Configure CPython 3.9.23 and add its `pyconfig.h`
directory, its source `Include` directory, and the pybind11 2.13.6
include directory. Run both residual groups separately with DPC++ host
and device. Pass `--compiler-option=-include` and
`--compiler-option=dpctl_capi.h` for the Cython group.
The completed Linux CPython 3.9 scope covers 113 changed headers in
both frontends. The two added headers `isin.hpp` and
`rich_comparisons.hpp` produced byte-identical host and device
constraint tables in their shared one-sided capture.
Separate Clang Windows C11 and C++20 passes reached `vcruntime.h` on
every changed header of the ten MKL Random wheel pairs, as well as
the changed modified-libfabric and UMF headers. The ledger keeps the
diagnostic for each applicable release and standard.
For the Windows oneDNN IOMP, TBB, and VCOMP pairs, Clang C++17
completed the comparison for `dnnl_version.h`. Each of the eight
other changed headers reached `vcruntime.h` on at least one side.
The Windows oneDNN DPC++ pair also completed `dnnl_graph_types.h`
in both frontends. The default driver searched the Linux host's
`/usr/include/limits.h`. Replaying that header with `-nostdinc` and
explicit DPC++ resource, Microsoft STL, and Windows SDK include
directories removed the host header from the search. Seven of the nine
changed headers still require `vcruntime.h` on at least one release.
With the same isolated include search, Windows Intel SYCL RT
2026.2.0 to 2026.2.1 completed the separate `sycl/version.hpp`
comparison in both DPC++ frontends. The five remaining headers
reach `vcruntime.h` in both releases through `sycl/sycl.hpp`.
The Windows Intel NumPy CPython 2.7 and 3.6 pairs have three completed
C/C++ header checks each. On both tags, the old wheel omits
`numpyconfig.h`, and the Windows compiler context lacks
`vcruntime.h` and `setjmp.h` where the other headers require them.
The changed `multiarray_api.txt` entry is a text API index in the
inventory. The compiler scope has 13 entries per tag.
For this SDK-only context, select `--platform win_amd64 --frontend cpu`
and pass the SDK's `ucrt`, `shared`, and `um` include directories as
separate `--compiler-option=-isystem` pairs. The recorded target is
`x86_64-pc-windows-msvc`. A complete toolset run also needs the MSVC
include directory. With the SDK alone, all four oneDNN wheel pairs
completed comparison of `dnnl_version.h` in C11 and reported zero
constraint findings. Their remaining selected C headers require
`vcruntime.h` in at least one release. The standalone oneTBB probes for
`version.h` and `detail/_config.h` require the MSVC C++ header
`<cstddef>`. The environment proxy returns HTTP 403 for the Visual Studio
release channel and `download.visualstudio.microsoft.com`, so this SDK
context has no MSVC toolset include directory.

The Windows oneDAL 2026.1.0 to 2026.2.0 Clang C++20 run compared six
of 321 changed headers. Use `--wheel-include .data/data/Library/include`
and `--wheel-include .data/data/Library/include/dal` with the SDK and
Microsoft STL includes. Retry the seven legacy algorithm headers with
`--compiler-option=-include --compiler-option=daal.h`. Retry the two
MPI communicator headers with `--include` pointing at the
`Library/include` directory from the Windows `impi-devel` 2021.19.3
wheel. Its SHA-256 is
`271aa3d94552643a2661da5fcd86837cb9cc745733f3362f80245c3c9404772c`.
All nine retries reached `vcruntime.h`. The original run and retries
account for the remaining 315 headers with `vcruntime.h` or `excpt.h`
diagnostics in the CPU profile.
For the data-parallel replay, select the changed `oneapi/` headers and
run DPC++ host and device separately with `-DONEDAL_DATA_PARALLEL`.
With `-nostdinc`, explicitly add the DPC++ resource and SYCL include
directories, Microsoft STL, the SDK include directories, and the Windows
MPI include directory used above. The ledger records these frontend
results separately from the CPU profile. In both DPC++ host and device,
all 40 changed `oneapi/` headers reach missing `vcruntime.h` on every
release that ships the respective header.

Clang also compared the IPP and MKL header pairs targeting macOS 10.12
on x86-64 and i386 with the open Darwin headers. The older IPP type
headers require `ippdefs.h` first. Include this umbrella when replaying
those headers. The receipts list Fortran files and modules outside of
the C and C++ comparison scope.
On Windows, Clang captured the removed Intel SciPy `stdint.h` in
C11 and C++20. On Win32, both profiles also compared the single
changed C/C++ header in the MKL pair, `mkl_version.h`. The five
changed Fortran entries remain in the wheel inventory.
For the DAAL `manylinux1_x86_64` pair, Clang C++20 covered all ten
changed headers. Pass `--wheel-include .data/data/include/dal` when
replaying `pca_types.h` and `library_version_info.h`. Their includes
are relative to the `dal/` directory.

For the legacy DAAL macOS 10.12 pair, the full grouped snapshot timed out.
The service-header retry compared four entries on x86-64 and i386
and reported zero constraint findings. For the broader x86-64 retry, use
`--compare-constraints --comparison-batch-size 8 --comparison-timeout 300`.
The five AST batches covered 39 headers with zero constraint findings.
Preincluding `services/daal_defines.h` recovered two more shared
`tree_traverse.h` headers. Their comparison reported zero constraint findings.
The separate dependency retry supplies `sql.h` from Apple's iODBC source and `k.h`
from KX's C interface, both pinned in the campaign ledger. With those
dependencies, all three data source headers completed comparison.
Preincluding `data_management/data_source/data_source.h` recovered
`data_source_dictionary.h`. All 45 changed headers present in both
wheels now have completed comparisons in both x86-64 and i386 contexts,
with zero constraint findings. The other 40 changed headers are one-sided.
With `daal.h` preincluded, 38 compile on each architecture in the version
that ships them. The two SQL internals also need the pinned iODBC headers.
The subsequent AST runs captured all 40 one-sided entries on x86-64 and
i386, including the two SQL headers with iODBC. The ledger records the
captured batches for each target.
On both x86-64 and i386, DAAL 2019.0 rejects the client that includes
`kdb_data_source.h` before `mysql_feature_manager.h`. KX's `k.h` defines
`nf` as a macro that expands inside DAAL's new local variable declaration
in `data_management/features/internal/identifiers_impl.h`. DAAL 2018.0.3
accepts that order. Reversing the includes or including only the MySQL
header compiles on both releases.
[KDB first](clients/daal/kdb-then-mysql.cpp) ·
[MySQL first](clients/daal/mysql-then-kdb.cpp) ·
[MySQL alone](clients/daal/mysql-only.cpp)

The older DPNP backend interface headers compile when their defining
umbrella and `sys/types.h` are included. The separate `dpnp_gen_*.hpp`
files are included inside backend kernel translation units with macros
and local variables supplied by those units. The DPNP kernel receipts
pin the tagged sources, dependency wheels and compiler arguments for
separate DPC++ host and device runs. The wheel's backend include
directory precedes the tagged source includes. To replay a recorded
translation unit, replace `${CAMPAIGN_ROOT}` in its arguments with the
directory containing the materialized wheels and toolchains.
With the legacy DPC++
nightly and oneDPL 2022.5.0, both passes compiled the original
`dpnp_krnl_elemwise.cpp` for DPNP 0.6.2 and 0.9.0.
For the 0.14.0 retry, use the dpctl 0.16.0
`dpctl/tensor/libtensor/include` directory for `kernels/alignment.hpp`.
The original elementwise and bitwise translation units compiled on
0.13.0 and 0.14.0 in both passes after extending the host syntax probe.
For 0.18.1, use DPC++ v6.2.1,
`onemkl-sycl-include` and `mkl-include` 2025.2.0, oneDPL 2022.9.0, and
dpctl 0.20.2. This combination compiled the old elementwise translation unit
in both passes. DPNP 0.19.0 removed that translation unit.
The syntax results and AST comparison results are recorded separately.
For the older DPNP public interfaces, compile the generated
`dpnp_gen_*_tbl.hpp` files through `dpnp_iface.hpp`. That header
supplies the operation macros before including the tables. The public
interface replay checks the compiler's dependency report and verifies
that every table operation appears as a template in the extracted
constraint table. Kernel implementation evidence is recorded separately.
Run `research/intel-pypi/check_dpnp_table_expansion.py` on each
completed interface receipt, with the original `--plan` and
`--wheel-headers` pointing to the directory of unpacked wheels. The
checker records each table's source hash, the matching AST snapshot hashes,
and names missing from the compiler evidence.
These kernel receipts apply to the wheel filenames in their recorded
commands. Earlier AST attempts recorded compiler timeouts and memory
pressure during large kernel dumps. The replay can raise the Clang
timeout and run one dump at a time. For 0.6.2 to 0.9.0, the serial device
retry produced both snapshots of `dpnp_krnl_elemwise.cpp`. The second
process exceeded its command budget after writing the snapshot. Loading
both snapshots and running the constraint detector yielded zero findings.
The host retry kept the new snapshot and recorded a killed old dump.
Clang's `dpnp_` name filter then recovered 194 old and 201 new template
entries from the wheel headers and found zero constraint changes in that
scope. The filter only covers matching declarations. Both full device
dumps for 0.13.0 to 0.14.0 exceeded the environment's 16 GiB memory limit.
The same name filter on the device passes recovered 522 wheel declaration
entries on each side and found zero constraint changes in that scope.

Running `--all-changed` with Clang C11 and C++20 covered MPI, oneCCL,
oneDNN, libfabric, UMF, and IPP Crypto headers outside the lexical
selection. The complete CPU receipts for `impi-devel`, `oneccl-devel`,
`onednn-devel`, `modified-libfabric`, and `umf` use Clang 19.1.7
with separate C11 and C++20 captures. For example, replay the first
three packages with the checked coverage gate:

```sh
for language_profile in 'c c11' 'c++ c++20'; do
  set -- $language_profile
  python -m abiforge.run.pypi_constraint_probe work/intel/constraint-plan.jsonl \
    --platform manylinux1_x86_64 --frontend cpu --compiler clang++ \
    --language "$1" --standard "$2" --all-changed --compare-constraints \
    --constraint-report-only --capture-one-sided-constraints \
    --record-dependencies --require-complete \
    --project impi-devel --project oneccl-devel --project onednn-devel \
    --out "work/intel/linux-core-constraints-manylinux1_x86_64-$2"
done
```

For `modified-libfabric` and `umf`, use `manylinux_2_28_x86_64` and
select those two projects. Both IPP Crypto aggregators needed the wheel's
`include/aggregator` directory. With that directory supplied, the
`aggregator/ippcp.h` entry in the Linux and Windows wheels still
requires `ippcp/ippcp.h`, a path absent from the compared include trees.
The C11 and C++20 replays on both platforms covered all seven changed headers with a
release-specific include directory containing byte-for-byte copies
of that wheel's public headers under `ippcp/`. Pass the directory's
parent through `--old-compiler-option=-I...` and
`--new-compiler-option=-I...`, and keep
`--wheel-include .data/data/include/aggregator` for the compatibility
headers. The receipts retain the raw wheel failure and the copied
header hashes for the replay.

The archived CPU profiles were also checked directly from the saved
Clang AST snapshots. The replay required both snapshots to contain
constraint inventories and recorded any headers the compiler dropped.
Each replayed scope records the old and new snapshot hashes and the
original compiler receipt. The Linux `mkl-include` version header
additionally completed fresh C11 and C++20 captures on i686 and x86-64.
The macOS 10.12 `mkl-include` replay captured the added
`mkl_sparse_qr.h` on i386 and x86-64 in both C11 and C++20. Its
one-sided AST receipts complete the C and C++ scope of the pair.

The `intel-numpy` 1.14.3 to 1.15.1 Linux C11 probe uses configured
headers from the CPython 2.7.18 or 3.6.15 tag, matching the wheel's
Python minor version. The `ufuncobject.h` entry also needs
`numpy/ndarraytypes.h` before it. All 12 changed C headers completed
comparison in C11 and C++20 on both Python ABIs, with zero constraint
findings. The C++20 configuration passes `-Wno-register` for the legacy
CPython declarations. The `multiarray_api.txt` member is API documentation.

For oneTBB 2023.1.0 to 2023.2.0 on Linux x86-64, Clang reported zero
constraint changes across all seven changed shared headers and the
standalone `oneapi/tbb.cppm` module. The two added internal headers have
one-sided AST captures. The flow-graph comparison and the phase-header
capture use `oneapi/tbb.h` as their prerequisite.

The 26 Linux `mkl-random` pairs outside the lexical selection have two
distinct pairs of header trees. Their representative Clang runs used
MKL headers 2024.2.2, CPython headers 3.12, and NumPy headers 1.26.4.
The 1.2.1 to 1.2.2 pair retained `randomkit.h` and reported zero
constraint findings in C11 and C++20. In the 1.2.2 to 1.2.4 pair, both
headers from the old wheel are absent from the new wheel, and both old
constraint tables were captured in C11 and C++20. Each of the 26 rows
points to the Clang evidence for its matching header trees under the
pinned include profile. The client using `irk_get_stream_size` confirmed
the source break in the newer pair, while the MKL control compiled
throughout.
[Randomkit client](clients/mkl-random/randomkit-client.c) ·
[MKL control](clients/mkl-random/mkl-control.c)

For a per-wheel run with the matching CPython version, filter the
`mkl-random` plan to one Python tag at a time. Use CPython 3.7.17, 3.9.23,
or 3.10.18 from the corresponding upstream Git tag. Run `configure` out
of tree and pass both the directory containing the resulting
`pyconfig.h` and the source `Include` directory. Use NumPy 1.21.6
headers from the Linux `cp37` wheel for Python 3.7 and NumPy 1.26.4
headers for Python 3.9 and 3.10. Use the same MKL 2024.2.2 include
wheel for both sides.

The dependency artifacts used for these replays have the following SHA-256
hashes.

| Artifact | SHA-256 |
| --- | --- |
| CPython v3.7.17 source archive | `a45db8cde5f53dde1a084d49f04fe1d496f98e6b8aa7b12a0a94a26a3e3f65b3` |
| CPython v3.9.23 source archive | `abd2b58174149d02c99f481173bc9ea61b144ecd674bd01f2313d07e16316f0c` |
| CPython v3.10.18 source archive | `c814ea19c92bd3bf7afc7aeaf5cf39df670fc277f4e3581a64d9341a47722d52` |
| NumPy 1.21.6 Linux CPython 3.7 wheel | `a6be4cb0ef3b8c9250c19cc122267263093eee7edd4e3fa75395dfda8c17a8e2` |
| NumPy 1.26.4 Linux CPython 3.12 wheel used for its headers | `675d61ffbfa78604709862923189bad94014bef562cc35cf61d3a07bba02a7ed` |

```sh
# Run once per Python tag. Select c/c11 and c++/c++20 in turn.
python -m abiforge.run.pypi_constraint_probe "$TAG_PLAN" \
  --platform manylinux2014_x86_64 --project mkl-random --frontend cpu \
  --compiler "$CLANGXX" --language "$LANGUAGE" --standard "$STANDARD" \
  --include "$MKL_HEADERS" --include "$PYCONFIG_DIR" --include "$PYTHON_HEADERS" \
  --include "$NUMPY_HEADERS" --all-changed --compare-constraints \
  --capture-one-sided-constraints --constraint-report-only --require-complete \
  --out "$TAG_AND_STANDARD_OUTPUT"
```

In the `libsvs` comparison, the same bundled assertion appeared as a
removal and an addition because Clang included a checkout directory in
the template argument's lambda type. After matching those owners by the
lambda's header and coordinates, the rerun reported zero assertion or
concept changes for the selected headers. Across the `libsvs` and
`scalable-vs` representatives, the
[left-alignment client](clients/svs/left-alignment.cpp) and the
[public formatting client](clients/svs/public-format.cpp) compiled
against both versions. The [center-alignment client](clients/svs/center-alignment.cpp)
hit the same bundled `fmt` assertion in all four wheels.

For Scalable VS 0.5.0 to 0.5.1, Clang C++20 compared all six changed
headers on Linux x86-64 and found zero constraint changes. The five
CPython variants have matching header trees in each release. The six
compiler dependency files cover both sides of the three AST batches and
contain no CPython or pybind11 includes. The ledger references the same
pinned compiler evidence for each variant.
The preprocessor outputs also match byte for byte for all five tags
when each wheel is replayed at the same installation path. The ledger
retains that proof separately under `verified_fixed_install_preprocessing`.
Use `research/intel-pypi/check_fixed_wheel_preprocessing.py` to repeat
the comparison with the recorded Clang receipt, a plan restricted to
the same releases and changed header set across tags, and the corresponding
materialized wheel header trees.

For Scalable VS 0.0.8 to 0.0.9, the Clang AST filtered to
`svs::index::flat` contains ten template entries on each side. The
constraints in that scope compare equal. The `FlatIndex::save` client
compiles on 0.0.9, the client requiring its absence compiles on 0.0.8,
and the `size()` client compiles on both releases. The Clang C++20
replay completed all 11 changed headers after splitting the group that
hit the memory limit. It reported no predicate changes for common
declarations and listed constrained declarations with new or removed
signatures.
[Save](clients/svs/flat-save.cpp) ·
[Absence of save](clients/svs/flat-no-save.cpp) ·
[Size](clients/svs/flat-size.cpp)

For the full Clang C++20 replay of this pair, add wheel include roots
`svs/include` and `svs/include/eve-2023.2.15`. Use the shared defines
`SPDLOG_FMT_EXTERNAL`, `SVS_INITIALIZE_LOGGER=0`, `SVS_ENABLE_NUMA=0`,
`SVS_CHECK_BOUNDS=1`, `SVS_VERSION_MAJOR=0`, and `SVS_VERSION_MINOR=0`.
Set `SVS_VERSION_PATCH=8` through `--old-compiler-option` and
`SVS_VERSION_PATCH=9` through `--new-compiler-option`, with `-D` on each
define. Use `--split-failed-batches` to recover from resource failures in
grouped AST dumps.

In the same pair, the filtered AST contains `compute_leanvec_matrix`
only in 0.0.9. Clang accepts the call with a compatible dataset and
thread pool on 0.0.9. It expressly diagnoses `ImmutableMemoryDataset`
and `ThreadPool` when the corresponding argument is `int`. An isolated
retry completed the full AST comparison for `leanvec.h`. The compact
report records the new template and both of its constraints. It found
zero predicate changes among declarations common to both snapshots.
The ledger counts these standalone snapshots for `leanvec.h` after
checking the wheel hashes, compiler flags, and old snapshot reference
and comparing the two constraint tables again.
[Valid pool](clients/svs/leanvec-valid-pool.cpp) ·
[Invalid dataset](clients/svs/leanvec-invalid-dataset.cpp) ·
[Invalid pool](clients/svs/leanvec-invalid-pool.cpp) ·
[Unchanged control](clients/svs/leanvec-control.cpp)

The Vamana per-thread batch-search customization point adds a
`const Index&` argument in 0.0.9. The Clang constraint tables preserve
the predicates on the callable and its `svs_invoke` overload. Compile
the signature client with `-DSVS_EXPECT_ORIGINAL_BATCH_SEARCH` or
`-DSVS_EXPECT_INDEXED_BATCH_SEARCH` and the same per-release compiler
profile. Without either define, the client checks that one of the two
signatures remains callable in a requires-expression.
[Vamana signature client](clients/svs/vamana-batch-search.cpp)

## Coverage priorities

| Surface | Evidence and next comparisons |
| --- | --- |
| Native objects and loader | Track versioned exports and imports, weak and unique bindings, aliases, IFUNC, TLS, visibility, dependencies, relocations, COMDAT, archive member selection, PE import libraries and Windows calling conventions. Check actual lookup, link and load with a frozen client. |
| CPU call and layout ABI | Exercise struct and union layout, packing, alignment, bitfields, base and virtual offsets, vtable thunks, RTTI and exceptions, callbacks, aggregate argument and return lowering. Select MKL LP64/ILP64, SIMD and OpenMP configurations explicitly. |
| Header API | Cover C and C++ entry points, preprocessor branches, overload resolution, default arguments, templates and explicit specializations, inline bodies, constexpr values, extensionless headers and transitive discovery. Use old source clients to verify changed resolution. |
| SYCL device ABI | Account for each target image and kernel, host registration, argument order and address spaces, specialization constants, compiled device libraries, subgroup requirements, ESIMD, device linkage and offload formats. Compare DPC++ output per target and run consumer checks where the device runtime is available. |
| Behavior | Freeze clients for allocation and ownership, error delivery, concurrency, numerical results and synchronization. Classify these with observed runtime effects for the exercised inputs. |

Package inventory, successfully extracted facts, changes with a checker
explanation, and changes verified against an independent oracle each
have their own denominator. Missing debug information, unparsed headers,
and untested configurations limit which conclusions a release supports.

[IntelAutomationEngineering]: https://pypi.org/user/IntelAutomationEngineering/
[sat-bot]: https://pypi.org/user/sat-bot/
[dpcpp-2024]: https://github.com/intel/llvm/releases/tag/nightly-2024-02-15
[windows-sdk]: https://www.nuget.org/packages/Microsoft.Windows.SDK.CPP/10.0.26100.3916
[cpython-3923]: https://github.com/python/cpython/releases/tag/v3.9.23
[ziglang-0141]: https://pypi.org/project/ziglang/0.14.1/
