# Signed C int and long in the first SysV integer argument

[AMD64 §3.2.3, lines 717–721](https://gitlab.com/x86-psABIs/x86-64-ABI/-/blob/e1ce098331da5dbd66e1ffc74162380bcc213236/x86-64-ABI/low-level-sys-info.tex#L717-721)
leaves the bits beyond an INTEGER object's memory representation unspecified.
The [clause ledger](sysv-amd64-clauses.csv) splits off `integer-excess-rdi`
as one fragment of the representation × argument interaction. It refines the
existing parameter-type change class.

## Profile and counterexample

Fix Linux x86-64 SysV LP64, little endian, two's-complement C17 and the
same default-visible, unversioned ELF function `long receive(T x)` on
both sides. The only parameter is a signed `int` or signed `long`.
Both occupy RDI. The two providers and probe use `-fcf-protection=none`
for the width-only experiment. The ELF check requires the absence of both
IBT and SHSTK flags in these providers. The result always occupies RAX. There is no hidden
pointer, variadic argument, linker interposition, header input or competing
export. The caller may supply any upper half for an old `int`. A caller
of the old `long` supplies all 64 bits.

| RDI | int reader | long reader | Consequence for a width change |
| --- | ---: | ---: | --- |
| `0x00000000ffffffff` | −1 | 4294967295 | A valid caller sees the wrong value in either direction |
| `0xffffffffffffffff` | −1 | −1 | The same call succeeds with either reader |

The first word can be produced by writing −1 to EDI. No assumption that
callers always clear or sign-extend the upper bits is needed. Widening
makes the reader consume previously unspecified bits. Narrowing drops
significant bits of old long values outside the signed int range.
The concrete provider returns the received value as a long. The old client
continues to call the same symbol after replacement and can observe the
changed argument in the result. There is no change to result transport.

## Machine-checked projection

[SysvIntegerExcess](../../formal/lean/AbiLean/SysvIntegerExcess.lean)
assumes the extracted scalar classes and names. Its proofs cover the
following steps.

* `same_transport` instantiates the existing SysV scalar classification
  and argument allocator at one general-purpose register in each bank.
  `all_words`, `every_int`, `every_long` and `decoded_ranges` cover the
  carrier and both signed domains. `excess_unobserved` holds for any two
  upper halves at fixed low bits.
* `sign_extension_iff`, `fits_iff` and `break_at_iff` characterize when
  the two decoders differ. `first_contact` locates the disagreement at
  `SysvBoundary.Slot.argument`. `verdict_execution_iff` equates BREAKING
  with the existence of a distinguishing one-contact client. An individual
  sign-extended call can succeed even when the edit is breaking.
* GCC spells the long type `long int` in DWARF and Clang uses `long`.
  Both use `int`. Preserve all three spellings per side for diagnostics.
  The full space contains 9 × 2^64 = 166,020,696,663,385,964,544 cases.
  `representative_mem` and `preserves` map every case to one of nine
  representatives preserving the full finding and the Boolean difference
  between the two decoded values. Equal widths collapse to one outcome.
  Four directed edits with different operands each have two possible
  call outcomes. `minimum` proves the nine outputs distinct and necessary.
  For diagnostics alone `reports_cover` and `minimum_reports` give five.
  This reduction does not preserve the exact two integers on every call.
* The [export](../../formal/fixtures/sysv_integer_excess.tsv) contains
  all nine spelling pairs on both words in the table. `replay_basis`
  checks that selecting the rows marked `basis` recovers the proved set.
  Columns are old and new spelling, word, old and new decoded value,
  selection, verdict, then the complete finding in the test's `_KEYS`
  order. The test compares the entire schema 8.0 `changes` array including
  IDs, wording, operands, impact, remediation and contract fields.
  The IDs and other presentation constants are measured fixtures.
  Lean proves preservation given these constants. It does not verify
  the formatter, ID generation or unrelated report metadata such as paths,
  file hashes, timings or aggregate release advice.

## Native replay and evidence limits

The [test](../../tests/test_sysv_integer_excess.py) builds ELF64 DSOs with
`-march=x86-64 -std=c17 -O2 -g -fPIC -shared -nostdlib -fno-stack-protector`
and `-Wl,--build-id=none,--hash-style=gnu`. Fixing the link options avoids
unrelated changes to runtime dependencies and ELF hash tables. The test
checks the defined global function in `.dynsym`, follows the parameter
and result DIEs to signed base types, and verifies the DWARF names and
byte sizes. Each fresh assembly probe forwards an unsigned 64-bit word
through the PLT unchanged. It links against the old provider. The glibc
loader selects the provider directory at execution with immediate binding.
Only the two DSOs enter the checker.

| Pair of evidence levels | Measured result |
| --- | --- |
| L1/L1, ELF and DWARF on both sides | All five reports match. Width changes give `func_params_changed` on `receive`, exit 4. Changed controls including equivalent long spellings give NO_CHANGE, exit 0 |
| L0/L0, stripped echo providers | int to long gives UNCONFIRMED, exit 1 and no findings |
| L1/L0, fixed int provider and stripped alternative | UNCONFIRMED with `dwarf_info_missing` for either alternative |
| L0/L1, stripped alternative and fixed int provider | UNCONFIRMED and no findings for either alternative |
| L0/L0, stripped alternatives with identical bytes | NO_CHANGE and no findings |

For the last three rows build two further versions with `return 0;`.
The int and long alternatives have byte-identical stripped DSOs per
producer. Keep an int echo DSO fixed on the other side. With DWARF the
same-width alternative changes behavior but keeps the ABI. The other
alternative changes the parameter contract. Erasing either side therefore
collapses two different required declaration reports, even if the checker
can inspect every retained byte. `verdict_evidence_iff` and `evidence_iff`
give the corresponding lower bounds for the two independent parameter
facts. This demonstrates a paired L1 minimum in the nested ELF/DWARF
budget for the declaration diagnostic. It does not prove a universal need
for DWARF when a header supplies the type or the provider is known to echo.
A constant function need never inspect its argument. Only the echo probes
above demonstrate the value mismatch in actual execution.

## Measurements and replay

Linux x86-64 AMD EPYC 9V74, glibc 2.41, GNU ld and strip 2.44,
GCC 14.2.0. Each timing is one pytest call including compilation and
checker invocations. The reduced test executes all nine representatives
on both sides using five CLI comparisons. The expanded sample crosses
four producer/type choices on each side and 30 register words per pair.
It compares 480 old/new observations, reusing each old output four times
for 600 total calls. Its eight equal-width pairs use separately compiled
volatile controls with different stripped bytes. The 200 value mismatches
come from 25 noncanonical words on eight width-changing pairs.

| Clang paired with GCC | Reduced | Expanded sample | Evidence erasure | Total pytest |
| --- | ---: | ---: | ---: | ---: |
| 19.1.7 | 3.70 s | 4.68 s | 2.82 s | 12.52 s |
| 22.1.8 | 2.47 s | 4.84 s | 3.20 s | 11.52 s |

Full enumeration was not run. Lean 4.15.0 checked the symbolic space,
built the module and exported the table in 10.31 s with dependencies
already built. Run from the repository root with the chosen `clang`
on PATH.

```sh
(
  cd formal/lean
  lake env lean AbiLean/SysvIntegerExcess.lean
  lake build AbiLean.SysvIntegerExcess
  lake env lean --run SysvIntegerExcessExport.lean > /tmp/sysv_integer_excess.tsv
  diff -u ../fixtures/sysv_integer_excess.tsv /tmp/sysv_integer_excess.tsv
)
python -m pytest -q -m integration tests/test_sysv_integer_excess.py --durations=5
```

The link from compiler emission and loader behavior to the model remains
empirical. Other registers, stack arguments, hidden arguments, integer
results with excess bits, unsigned types, `_Bool`, `_BitInt`, variadics,
C++ linkage and arbitrary body-dependent behavior remain outside this proof.

## Independent CET delta

The first cross-compiler run on Ubuntu also changed the GNU property
note. A GCC default of `-fcf-protection=full` and a Clang default of
`none` reproduced the two unexpected reports locally. The compiler flags
are now explicit, and every ELF fixture is checked for the expected
`GNU_PROPERTY_X86_FEATURE_1_AND` bits. No finding is filtered out.

The separate `test_integer_excess_with_cet_delta` changes both flags
from present to absent. It observes the following three cases.

| Argument | Facts on both sides | Verdict | Findings |
| --- | --- | --- | --- |
| int to int | L1 | COMPATIBLE_WITH_RISK | cet_protection_weakened |
| int to long | L1 | BREAKING | func_params_changed and the same CET finding |
| int to long | L0 | UNCONFIRMED | cet_protection_weakened |

The note alone cannot establish a failing call. For example, rejection
would require an active loader policy refusing a DSO without the required
properties. Establish the policy for this process and the active hardware
features before inferring that scenario. The int-to-long argument witness
needs neither. The loader question remains open in the ledger. The five
reports proved above have a fixed CET profile.

With GCC 14.2 configured through a wrapper to default to full protection
and Clang 19.1.7, the corrected reduced, expanded, erasure and CET tests
took 2.44, 2.30, 1.73 and 0.51 seconds respectively (7.68 s total).
The earlier timings above measure the width-only experiment on hosts
where the two unmodified defaults agreed.

## All final CET masks

The thirteenth fragment crosses the fixed receive signature family above
with both bits of GNU_PROPERTY_X86_FEATURE_1_AND (AMD64 §13). It considers
the final ELF DSO after linking. Mask zero includes an absent property.
The four compiler options for -fcf-protection are none, branch, return
and full. The test checks the resulting IBT and SHSTK bits on each DSO.
The recording of final bits does not establish that all input relocatable
objects were compiled consistently or that CET is active.

For a fixed width pair, equal masks yield the same report. A proper
superset gives cet_protection_improved. Loss of either bit gives
cet_protection_weakened, including IBT to SHSTK and the reverse.
In either swap the operands retain the gained bit. The risk text in
the fixture records checker output. Its description of enforcement
is conditional on runtime policy. For an actual load failure establish
that this process enforces the dropped feature, supports it on this CPU
and kernel, and rejects legacy DSOs rather than allowing a fallback.
No rejection was inferred or tested here.

SysvIntegerCet.breaking_iff proves that BREAKING in this fragment
requires and suffices for a width mismatch observable by some old caller.
SysvIntegerCet.preserves_joint preserves the verdict, ordered finding
fields and the bit saying whether the decoded values differ. The proof
uses the previous width projection for every input word. The declared
domain has 16 × 9 × 2^64 cases. Two probe words give 288 scenarios
over 144 release pairs. Removing redundant equal masks and applying
the width basis gives 13 × 9 = 117 observations over 65 release pairs.
SysvIntegerCet.minimum_joint proves the lower bound by the product of
distinct width observations and distinct note findings. It counts
scenarios, not invocations of the checker. The native harness batches
both probe words in one executable per old release, so the reduced run
also executes 13 redundant words as controls.

The exporter writes the 16 mask pairs with the nine verdicts in
SysvIntegerExcess.pairs order and the optional full CET finding to
formal/fixtures/sysv_integer_cet.tsv. The test joins these with the
width findings, compares the entire changes array and checks exit status.
The full run includes the three weaker projections L0/L0, L0/L1 and
L1/L0 on each int to long transition. Both final ELF masks suffice
for the note finding and mask_evidence proves that losing either
mask can hide its presence. Both declared types are needed for the
joint report by SysvIntegerExcess.evidence_iff with fixed masks.
The masked bodies in the width experiment demonstrate type erasure.
This lower bound concerns the projected facts. It does not exclude
other channels such as headers.

GCC 14.2 and Clang 19.1.7 on glibc 2.41 took 31.89 seconds for the full
native run (including 48 weaker comparisons) and 10.60 seconds for
the representatives. Both timings include compilation. The earlier
full run without the 32 asymmetric comparisons took 22.92 seconds.
