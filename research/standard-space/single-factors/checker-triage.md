# Checker support for the N3337 witnesses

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
