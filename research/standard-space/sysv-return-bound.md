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

In `test_saved_register_matrix` the five stripped libraries have byte-equal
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
