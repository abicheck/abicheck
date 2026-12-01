# Checker support for the N3337 witnesses

## All registered single-factor clients (C++11 through C++23)

[Per-client results](paired-client-results.csv) cover all 1,409 registered
edition/edit pairs. On Linux x86-64, GCC 14.2 built stripped old and new
shared libraries. CastXML supplied the public headers for L2. GCC and
Clang 19 independently compiled the same unchanged client against each
release. The audit compares their outcomes with the model, then checks the
public comparison workflow both with and without the paired probe findings.

| Old client against replacement | Pairs | L2 alone | With paired probes |
| --- | ---: | --- | --- |
| Both compilers reject | 1,320 | 442 BREAKING, 415 API_BREAK, 435 NO_CHANGE, 20 COMPATIBLE_WITH_RISK, 8 COMPATIBLE | 442 BREAKING, 878 API_BREAK |
| Both compilers accept | 89 | 77 NO_CHANGE, 7 COMPATIBLE_WITH_RISK, 5 API_BREAK | Same verdicts, zero consumer rejection findings |

Each rejected client was identified by name on both compilers. For example,
removing an include guard breaks a client that includes the header twice;
the saved L2 snapshots still give NO_CHANGE for this use. Removing a
template parameter default now gives API_BREAK at L2 for a class template whose
minimum argument count increases. A compiler probe remains necessary to attribute a break
to a particular use. Five compiling runtime-only constexpr clients received
API_BREAK because other clients may require a constant expression.

The old GCC object also linked against both releases in the 190 parameter
cases. All 170 replacement link failures received BREAKING. The 1,219 header
cases measure compilation only. Runtime behavior, interactions among edits
and arbitrary downstream programs require separate evidence.

Run one edition from the repository root with GCC, Clang and CastXML on PATH:

```sh
PYTHONPATH=. python research/standard-space/single-factors/audit_paired_clients.py --std c++17 > cxx17.csv
```

The pre-fix audit of five editions took 5 min 50 s elapsed locally with up to four parallel
workers. PR CI exercises four representative edits. Scheduled and manual runs
replay every registered edit in five edition jobs and upload their CSVs.


## Header-only template and lookup replay

Extractor generation 107 retains the minimum number of explicit arguments
for a namespace-scope class template. A trailing pack contributes zero.
CastXML uses its actual C++ parse mode even when the XML contains only
unmangled C exports. Removing a default or adding a required argument now
reaches API_BREAK on all 15 registered template cases across the five editions.
Stored snapshots retain the fact. Snapshots made before this change can be
regenerated from the headers to pick it up. Four concept/constraint cases
also moved from NO_CHANGE to COMPATIBLE_WITH_RISK. Of the 1,320 compiler
rejections, 857 now receive a strict L2 verdict (842 previously).

[Header lookup results](header-lookup-results.csv) record a separate replay
using only the old public header to generate small C++ programs. The replay
asks Clang for the baseline AST, freezes the generated expressions, and
submits the same probes on both releases through the checker's matrix API.
Both GCC and Clang reject 25 previously valid expressions across the five
editions and preserve 25 others. Another 15 expressions already failed on
the baseline and are excluded from rejection findings. For all 25 edition/edit
pairs the stored L2 snapshots alone give NO_CHANGE; paired header-derived
probes give API_BREAK. The replay exercises namespace aliases, namespace
imports, zero-argument inherited overloads and repeated inclusion.

```sh
PYTHONPATH=. python research/standard-space/single-factors/audit_lookup_contracts.py
```

## Historical C++11 baseline

The baseline has 251 source rejections and 14 compiling controls. Of the
251, 104 returned NO_CHANGE, COMPATIBLE or COMPATIBLE_WITH_RISK on the
original GCC 14.2 / CastXML run with the optional Clang AST unavailable.
The [baseline](n3337-minimum.csv) includes 10 parameter pairs. Its nine
frozen-link failures were all BREAKING. The remaining 255 pairs exercise
headers; their link outcome is unmeasured.

## Experiments

1. Re-run the minimum with the Debian Clang 19.1.7 driver on PATH, keeping
   GCC 14.2 as producer and CastXML as primary frontend. Four of the 104
   now return API_BREAK for loss of constexpr. Seven return
   COMPATIBLE_WITH_RISK, 92 NO_CHANGE and one COMPATIBLE. Across all 265
   pairs, enabling the supplemental AST also raises the verdict on a
   compiling runtime-only constexpr client and lowers one template-argument
   example from API_BREAK to COMPATIBLE_WITH_RISK. A global interface
   verdict and an individual client's compilation outcome answer different
   questions.
2. Compile the frozen header clients with Clang 19.1.7 and extract both
   provider TUs with the stock L4 source extractor, link their public
   surfaces and call diff_source_abi. All 255 old clients compile; the 242
   replacement rejections and 13 compiling replacements agree with GCC.
   Compare **finding kinds**, since these are additional source facts and
   do not constitute the merged compare command's final verdict. All rows
   completed without partial or failed extraction families. The
   [per-header results](n3337-source-replay.csv) include the controls.

Run from the repository root with GCC, CastXML and Clang on PATH:

```sh
python research/standard-space/single-factors/minimum_witnesses.py --replay /tmp/with-ast.json > /tmp/with-ast.csv
python research/standard-space/single-factors/replay_header_sources.py --clang clang++ > /tmp/source-replay.csv
```

## Findings on the 104 rows

With the revised L4 extractor 86 rows have a concrete macro, function,
type, template or constant finding. Before the fix 80 did. Six additions
come from preserving the invocation form of a macro (one), constructor
initialization (three), and the type operand of sizeof (two). Four more
rows are explained by the supplemental L2 constexpr finding. The table
below covers the remaining 14. The exception-list override has a generic
source/binary provenance finding, which is excluded from the 86.

| Remaining pairs | Count | Proposed checker work and acceptance control |
|---|---:|---|
| Namespace alias rename/retarget, namespace re-exports and hidden base overload | 7 | Persist public namespace and using-declaration targets, including lexical scope and the nominated base overload. Reuse the Clang type-identity index and match stable qualified targets across checkouts. Detect removal or retargeting and verify an unaffected sibling and an equivalent alias chain. |
| Dynamic exception specification, conditional noexcept, and narrowed allowed exception types on an override | 3 | L2 already reports risk on these three. Compare the normalized exception contract and verify the old call/override under the declared standard. Reordering an allowed list and replacing throw() with noexcept must preserve the relevant nonthrowing use. |
| Added effective macro after removing an undef, lost transitive standard-header declaration, and removed include guard | 3 | Capture public preprocessing dependencies when available. Confirm the effect with a client that tests macro absence, transitive availability or repeated inclusion. An added macro or removed include in isolation is insufficient proof of a broken client. |
| Explicit instantiation declaration changed into a definition | 1 | Preserve instantiation kind, specialization and owner TU. Compile an old client that owns its own explicit definition; include a client that only consumes the specialization as a control. |

## Supporting every concrete client

Use the existing probe spec and compiler configuration to carry a caller's
frozen translation unit. The current probe harness stores errors on
ProbeResult; diff_build_config aggregates declarations and configuration
floors. Add a paired observation for **the same** probe contents, compiler,
dialect, flags and dependency environment against the two header trees.
Record a source regression when the baseline succeeds, both provider sanity
checks succeed and the replacement client is rejected. Record missing tools,
timeouts, crashes and invalid baseline clients as inconclusive. Carry source
and configuration identities, the diagnostic, and the compilation step
separately from snapshot extraction. Older matrix files lack this evidence
and should remain inconclusive for this comparison. This extends the product
report and needs a schema/policy decision before becoming a gate.

Keep static risk and demonstrated rejection distinct. For example, reversing
two captures in a macro produces a public_macro_value_changed finding, but
this campaign's client still compiles. Two other compiling controls have
inline_body_changed. For the concrete-client mode the acceptance target on
this matrix is 251 source rejections, 14 compiling controls, and independent
link outcomes for the ten parameter pairs. No claim about arbitrary future
clients follows from this finite oracle.

## Full registered edit replay

The [per-edit measurements](registered-client-results.csv) include every
applicable member of PARAMETERS and HEADERS on Linux x86-64. There are 301
distinct edits and 1,409 edition/edit pairs. The denominator excludes option
sweeps, reference-only reduction candidates, and combinations of edits.
Each parameter pair uses GCC 14.2 to compile the client and link its frozen
object; each header pair checks compilation on GCC 14.2 and Clang 19.1.7.
All original clients compiled. Both compilers agreed on all 1,219
replacement header clients. Every failed frozen link was attributed to the
client's imported symbol. The L2 verdict uses CastXML with Clang available.
The L4 column records findings from the independent Clang source replay.
An empty link or Clang observation means that lane did not make that check.

| Standard | Pairs | Replacement rejected | Still compiles | Frozen link failures | Rejected with L2 BREAKING or API_BREAK |
|---|---:|---:|---:|---:|---:|
| C++11 | 295 | 275 | 20 | 33 | 174 |
| C++14 | 295 | 275 | 20 | 33 | 174 |
| C++17 | 274 | 257 | 17 | 34 | 164 |
| C++20 | 273 | 257 | 16 | 35 | 163 |
| C++23 | 272 | 256 | 16 | 35 | 162 |

Across editions 1,320 replacement clients were rejected. The L2 verdict
was BREAKING or API_BREAK for 837, NO_CHANGE for 444, COMPATIBLE_WITH_RISK
for 31 and COMPATIBLE for eight. These frequencies count repeated edits
under different standards. All 170 frozen-link failures were BREAKING and
the 20 successful links were NO_CHANGE. The extra 30 C++11 cases beyond
the minimum include 27 parameter pairs and three compiling header controls.
The runtime-only constexpr client still builds even though removing constexpr
breaks other uses of the same API.

### Reproducing the disputed outcomes in the command-line checker

For the 14 residual C++11 cases and four later-edition headers, both
compilers also built a separate sibling client against both releases.
For example, the old namespace-import client fails to resolve X while a
client using A::X still compiles. Each release was built as a stripped
shared library with a real provider compile database. The two probe bodies
are outside that database. Each pair was dumped with its shipped header,
build information and sources, then passed to `abicheck compare --depth
source`. The [CLI results](disputed-project-results.csv) retain both
compilers' rejection messages, the source-fact producer, verdict, exit code
and finding kinds.

For the 14 C++11 cases, both frontends gave NO_CHANGE on eleven and
COMPATIBLE_WITH_RISK on the three exception-contract changes. All returned
exit code zero under the tested default policy. The 14 negative clients and
their 14 preserving siblings distinguish actual client fallout from merely
observing that a header changed.

| Later use | Why the client fails | CastXML source-depth verdict | Clang source-depth verdict |
|---|---|---|---|
| C++17 deduction guide | Deduction now returns S<int> where the old client requires S<long>. Explicit construction of S<long> still works. | COMPATIBLE_WITH_RISK | NO_CHANGE |
| C++20 requires clause | A char argument no longer satisfies the constraint; an int argument does. | NO_CHANGE | COMPATIBLE_WITH_RISK |
| C++20 named concept | The assertion on C<char> fails while C<int> still holds. | NO_CHANGE | COMPATIBLE_WITH_RISK |
| C++20 designated initializer | Field order changed. Designating both members in the old order fails; designating only x still works. | BREAKING | NO_CHANGE |

**The role of type exposure was tested independently.** Adding an unchanged
export taking S* to both designated-initializer releases made both frontends
report BREAKING, with type_field_offset_changed and exit 4. The original
header-only use is already source-incompatible without this export. The
CastXML source producer also reports templates as unsupported in its fact
coverage; enabling source depth alone does not select the Clang producer.

For detector work, prioritize public name lookup and explicit instantiation
for the C++11 cases, and deduction-guide signatures and constrained-call
acceptance for the later cases. Track declaration-order changes for a
public-header aggregate even when no exported signature mentions it; assess
ABI layout impact separately. Keep the actual old-client rejection and the
still-compiling sibling visible when deciding a project's gate.

Reproduce from the repository root with the project environment, GCC, Clang,
CastXML and abicheck on PATH:

```sh
python research/standard-space/single-factors/audit_registered_clients.py --std all > all-edits.csv
python research/standard-space/single-factors/replay_disputed_projects.py --frontend castxml
python research/standard-space/single-factors/replay_disputed_projects.py --frontend clang
python research/standard-space/single-factors/replay_disputed_projects.py --frontend clang --expose-record
python research/standard-space/single-factors/replay_disputed_projects.py --frontend castxml --expose-record
```

### Comparing the same consumer across releases

Run `replay_disputed_projects.py --with-probes --frontend clang` (or
`--frontend castxml`) to supply both measured consumer matrices through
the normal comparison CLI. The [36 paired results](matched-consumer-results.csv)
include the compiler errors and per-frontend verdicts for all 18 edits.
The two compilers reject the affected client only on replacement; the
preserving client compiles on both releases. For each frontend 17 cases
return API_BREAK (exit 2), and the designated initializer also produces a
layout finding and returns BREAKING (exit 4). Without matrices, the
Clang global-record closure fix alone now retains both field offset changes.
