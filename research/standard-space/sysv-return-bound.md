# Exact report bound for joint return state

The scope is one fixed symbol in
[`AbiLean.SysvBoundary.JointReturn`](../../formal/lean/AbiLean/SysvBoundary.lean).
A leaf records losses of RBX, RSP, MXCSR control, x87 control word, DF,
RBP, R12 through R15, and x87 mode after MMX. The theorem `independent`
constructs a leaf that toggles any chosen coordinate of any mask while
preserving the other ten. Theorems `exactMask` and `minimum_masks` give
the exact state count of 2,048.

For old and new loss sets A and B, a caller can rely on a component
preserved before and lost now exactly when K = B ∖ A is nonempty
(`exists_caller`). The rendered old operand distinguishes a fully preserving
provider from a partially preserving one when there is a finding.
The rendered new operand identifies K. The proof of `labels_injective`
uses the prefix-free label dictionary to recover the mask from the joined
text. Thus even equality of rendered diagnostics forces equality of the
representative index.

| Condition | Representative (old, new) | Outcomes |
| --- | --- | ---: |
| K empty | (empty, empty) | 1 |
| K nonempty, A empty | (empty, K) | 2,047 |
| K nonempty, A nonempty | (complement of K, K) | 2,046 |

The last row requires K to be proper because A is disjoint from K.
For all 4,194,304 ordered pairs, `covers_reports` proves equality of
the complete modeled report with one of the 4,094 representatives.
`distinct_reports` separates the representatives and `minimum_reports`
bounds the length of every covering list of pairs from below.

The two export tables retain uniform 2,048-row indexing. At a fixed
symbol the partial table repeats the ordinary outcomes at masks 0
and 2,047. Multiple symbols can share a DSO. The count bounds per-symbol
reports only. Machine-code extraction, agreement with the Python checker
and realizability on a concrete toolchain require separate evidence.

## Necessary evidence on each side

`evidence_injective` allows two different, independently computed summary
functions and an arbitrary Boolean judge. Exact verdicts require both
functions to be injective on the 2,048 masks. If two different masks had
the same summary on either side, both ordered comparisons would agree with
a self-comparison. Neither mask could then contain a bit missing from the
other. This forces equality. Eleven bits per side suffice at a fixed symbol
with a known body. The proof concerns fixed-width summaries of that state.
It does not require the checker to store any particular encoding.

In `test_saved_register_matrix` the six stripped libraries have byte-equal
dynamic symbol and string tables, dynamic section and GNU version tables.
With the new DSO fixed, switching the baseline from preserving to all-loss
changes the verdict. With the old DSO fixed, replacing the new DSO by
the restored control changes it again. Thus that metadata projection is
insufficient on either side. L0 also supplies the executable bytes, which
distinguish those cases. The test makes no equality claim for build IDs.

Run from `formal/lean` with the pinned toolchain.

```sh
lake build AbiLean.SysvBoundary
lake env lean --run SysvJointReturnExport.lean | diff -u ../fixtures/sysv_joint_return.tsv -
lake env lean --run SysvJointReturnExport.lean partial | diff -u ../fixtures/sysv_joint_partial.tsv -
```

## Interactions within the normal-return observation

[The table of 64 groups](sysv-return-combinations.csv) partitions verdicts
by exactly which of P1 through P6 suffer a new loss. It contains all
15 pairs, 20 triples, 15 quadruples, six quintuples, the six-way case,
six singleton cases and the empty case. An exact loss mask K admits
three choices (00, 10, 11) of old and new loss bits outside K and one
choice (01) inside. Thus 177,147 pairs have no new loss. The other
4,017,157 pairs produce a finding. The counts by group are computed in
Python and checked against the operands in both Lean exports. Regenerate
with `python -m abiforge.run.sysv_boundary_audit --return-combinations`.

The replay with the metadata equality checks took 45.99 s for GCC and
43.04 s for Clang on the reference host. These groups subdivide existing
experiments. They leave open the mechanism behind an effect, such as
reloading a saved register from the wrong stack address, and any use of
these components before normal return.

## Combining return components

A local report can be empty for two different reasons. A function may
preserve RBX in both releases or it may clobber RBX in both. If RSP is
newly lost, the first case prints `ABI state preserved` as the old
operand and the second prints `preserved: RSP`. A reducer that caches
only the local report will conflate these cases.

For a set M of components, retain the pair

    ((B ∖ A) ∩ M, A ∩ M = ∅).

`JointReturn.replace_slice` proves that equal summaries can replace one
another under every old and new assignment to the complement. It preserves
the verdict and all fields of `finding`, including the two operands and
text. Conversely, for any proper M, take an empty old complement and
lose one component outside M in the replacement. The new operand now
identifies the local loss set by projection. A finding is guaranteed,
so the old operand also reveals whether A intersected M.
`JointReturn.distinguishing_context` proves that this single context
distinguishes any two unequal summaries. Thus every exact compositional
summary must distinguish those states. For all eleven components together
there is no outside bit, and the earlier 4,094-report bound applies.

In the CSV, support is the union of all component bits belonging to the
selected families. P1 includes six GPRs. The outside_bit column supplies
one disjoint bit for each of the 63 proper supports. The generated Lean
checks verify disjoint availability for each row. The sixth provider
clobbers just that one bit in the baseline, with the new provider losing
the selected components. For the full family set a free GPR is used if
available. When all eleven bits change, the baseline must be clean.
The partial and single baselines must produce identical complete modeled
findings. The fresh assembly probe confirms their different physical losses
where the complement has more than one bit.

The ledger now joins all 57 groups of two or more families. Five pairs
already had named dependencies. The 10 additional pairs and 42 larger
groups describe joint outcomes at normal return. Each obligation retains
its open status for unmodeled execution paths and instruction semantics.
This partition adds no new witness IDs or independent bounded fragments.

With all six DSOs the 2,048-symbol native replay took 55.16 seconds on
GCC 14.2 and 47.39 seconds on Clang 19.1.7. The separate Python operand
comparison over all 4,194,304 pairs took 66.36 seconds. The native timings
include assembly, linking, hardware observation and eight CLI comparisons
each. These workloads measure different layers and cannot establish a
speedup ratio.
