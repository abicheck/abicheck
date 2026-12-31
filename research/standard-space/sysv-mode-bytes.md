# DF and x87 mode on a normal return

P3 and P6 share one diagnostic. Clearing the direction flag leaves the MMX
obligation intact. EMMS alone leaves DF intact. An old provider that lost
one property can still preserve the other. The question is whether a
caller could depend on a property that only the replacement loses.

## Quantified fragment

Consider a non-interposed AMD64 leaf entered in x87 mode with DF clear.
Assume ordinary completion with available instructions and no pending FP
exception. Entry starts on the first byte. The symbol has 1–96 bytes,
including its terminating near RET (C3) and any unreachable suffix.
Before RET, concatenate any of these encodings at instruction boundaries.

| Bytes in hex | Instruction | State update |
| --- | --- | --- |
| 90 | NOP | Neither coordinate changes |
| FD or FC | STD or CLD | Set or clear DF |
| 0F 77 | EMMS | Return to x87 mode |
| 0F EF, 0F 6F or 0F 7F followed by C0–FF | MMX PXOR or MOVQ between registers | Enter MMX mode |

A C3 inside a ModRM byte is an operand. A C3 at a boundary ends execution.
The premises exclude outgoing calls, extra prefixes, memory operands, other
instructions and nonlocal exits. Intel SDM instruction semantics and AMD64
psABI §3.2.1 supply the transition contract. This fragment does not certify
other producers of DF or MMX state.

## Proof and counts

[The Lean module](../../formal/lean/AbiLean/SysvModeBytes.lean) proves
both directions of decoding (`decode_iff`), agreement with independent
last-writer semantics (`execute_eq`, `observe_iff`) and equality with the
joint preservation projection (`project_exact`). `raw_reduction` preserves
the finding flag, code, symbol, operands and text for any fixed symbol.
`minimum_states` and `minimum_raw_reports` prove sharp bounds of four
states and six distinct reports. The output of this rule is a finding or
silence. An overall compatibility verdict requires all the other checks
and information about their coverage.

[The exact counts](sysv-mode-matrix.csv) are a Python calculation. Count
prefixes by length and final state. There are three one-byte choices, one
two-byte choice and 192 three-byte choices. With n bytes before RET,
there are (256^(96−n)−1)/255 possible suffixes including the empty one.
Without suffixes, the complete ordered matrix has about 2.423368 × 10^160
pairs. Including them it has about 3.795381 × 10^457. The recurrence
counts both without enumeration. It took 4.65 ms per calculation of the
six rows (best of three batches of 100). The full matrix was never run.
A small exhaustive check decodes all 1,500 bodies through five bytes with
no suffix. Each of the [16 ordered mask pairs](../../formal/fixtures/sysv_mode_bytes.tsv)
belongs to one of the six rows. Nine have no new loss.

## Measured evidence

The [hardware replay](../../tests/test_sysv_mode_bytes.py) builds five
different stripped DSOs for each compiler. The caller observes DF via
PUSHFQ and the abridged x87 tag word via FXSAVE, then repairs both before
calling libc. All 196 encodings are exercised with four initial and four
final states inside the function. This gives 3,136 exports per DSO and
15,680 measured returns per compiler. Every operation has a case where
RET follows immediately. The other cases force transitions after it.

The caller is generated for the experiment. The checker only receives
old and new ELF files. Their dynamic symbol, string, dependency and version
tables match byte for byte. With either side fixed the other can change
the verdict, so this metadata projection is insufficient on both sides.
The L0 code bytes suffice. On c211ab075, both GCC and Clang comparisons
found 476 of the expected 1,372 violations. MOVQ accounted for all 896
omissions. The two changed controls have an empty change list. Binary
depth leaves overall compatibility unconfirmed without type facts.

On GCC 14.2.0 the full replay took 87.05 s. On Clang 19.1.7 it
took 116.05 s. Six CLI comparisons per compiler exercised 37,632 pairs
of exports across both toolchains. All 14,896 findings agreed with the
Lean table, including symbol substitution, operand order and wording.

## Reproduction

From the repository root with the reference tools on PATH, run

```sh
(cd formal/lean && lake build AbiLean.SysvModeBytes)
(cd formal/lean && lake env lean --run SysvModeBytesExport.lean) | diff -u formal/fixtures/sysv_mode_bytes.tsv -
python -m abiforge.run.sysv_mode_matrix | diff -u research/standard-space/sysv-mode-matrix.csv -
python -m pytest -q --durations=4 tests/test_sysv_mode_matrix.py tests/test_sysv_mode_bytes.py tests/unit/extract/test_elf_sysv_return.py
```

The hardware results and the Python checks give experimental evidence of
correspondence. A mechanized refinement to the implementation and to an
ISA model remains open.
