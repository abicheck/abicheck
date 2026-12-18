---
doc_type: contributor
level: expert
lifecycle: active
generated: false
---

# Abiforge: compatibility-space coverage and justified test reduction

**Status:** Proposed research plan, 2026-11-20. This document does not change
coverage claims, runtime behavior, or CI selection. Initial local pilot results
are exploratory; publishing reproducible receipts is an acceptance condition below.

The [compatibility basis plan](abiforge-compatibility-basis.md) tracks the
implemented array-address pilot and assigns the next research branches.

## Problem and intended result

A maintainer needs to know which compatibility obligations a product creates,
which are checked with the available evidence, and how much validation costs.
Counting generator operators or finding kinds does not answer that question:
a model can cover every class it lists while omitting a language mechanism,
composition context, platform, or consumer use.

The research goal is to derive exact reductions for selected contract fragments,
and conservative or explicitly bounded alternatives elsewhere. The deliverable
is a product-specific coverage profile and validation plan, with the assumptions
behind every reduction. It is not a percentage of all C++ or a universal cutoff
on program size, nesting depth, or number of interacting features.

This plan owns the research questions, literature reuse, and acceptance criteria
for reduction beyond bounded enumeration. It complements, rather than replaces:

- [Formal methods and generator completeness](formal-methods-and-generator-completeness.md):
  existing formal experiments, generator enumeration and oracle claims.
- [Completeness by evidence and the generator-validator](abicheck-abiforge-completeness.md):
  evidence-conditioned checker coverage and integration workstreams.
- [Closed layout fragment](https://github.com/abicheck/abicheck/blob/b0b8793989c150a5b05f48e4e999a7df4219365a/formal/FRAGMENT.md) and
  [record-edit fragment](https://github.com/abicheck/abicheck/blob/b0b8793989c150a5b05f48e4e999a7df4219365a/formal/RECORD_EDIT_FRAGMENT.md): existing
  bounded spaces and their empirical/assumed/proved boundaries.

## Research questions

1. **Scope:** what independent grammar and ABI rules define the obligation space?
   Which constructs, edits, consumer contexts and configurations remain outside it?
2. **Reduction:** which observations admit a finite exact abstraction, an inductive
   rule, or a proved small-counterexample bound? Which compositions preserve it?
3. **Implementation transfer:** when does checking representatives validate the
   checker itself, rather than only its abstract specification?
4. **Relevance and cost:** how much of real product contracts falls inside these
   fragments, and do reductions save time after analysis and extraction overhead?

An obligation is an entity or relation in the public contract, a change class,
a consumer context, and a feasible configuration. Identify old and new contexts:
a new dependency can invalidate selection based on the old graph alone.

## Evidence vocabulary and denominators

| Result | Permitted claim | Not established |
|---|---|---|
| Modeled class has an operator | Generation support for that class | Completeness of the class taxonomy |
| Exhaustive bounded corpus | Every valid case within explicit bounds ran | Arbitrary sizes, nesting or interactions |
| Exact abstraction / quotient | A stated observation is preserved under its premises | Numeric values or other observations omitted from the abstraction |
| Sound overapproximation | A proved safe conclusion is valid; unknown may remain | Complete classification without false alarms |
| Safe regression selection | Fault-revealing tests from an existing suite are retained under stated assumptions | Detection of faults absent from that suite |
| Constrained t-way coverage | All feasible assignments to t factors are represented | Faults requiring more factors or a correct oracle |
| Statistical evidence | A distribution-specific estimate with sampling assumptions | Adversarial worst-case completeness |

Report model coverage, generated cases, executed cells, oracle-confirmed cases,
observable obligations, exact matches, false positives, misses and unknowns
separately. An unavailable toolchain is not an impossible configuration; an
unobservable finding is not a clean compatibility result. Retain exclusions in
the product profile instead of silently shrinking the denominator.

A proof that two cases have the same ABI observation does not prove that a buggy
checker treats them identically. Transfer needs a refinement/factorization proof,
or remains experimental evidence. Do not replace the full regression suite merely
because all model classes have representatives.

## Reuse existing work

| Work | Reuse in this project | Boundary / integration cost |
|---|---|---|
| Ramananandro, Dos Reis, Leroy, **Formal verification of object layout for C++ multiple inheritance**, POPL 2011 ([paper, Coq sources](https://gallium.inria.fr/~tramanan/cpp/object-layout/)) | Well-formed hierarchies, layout correctness constraints, common-vendor ABI algorithm, empty-base optimization proofs | Not a cross-version compatibility theorem. Published development targets Coq 8.2pl1; reproduction/porting must be evaluated before committing to reuse |
| Cousot & Cousot, **Abstract interpretation**, POPL 1977 ([author copy](https://cs.nyu.edu/~pcousot/COUSOTpapers/POPL77.shtml)) | Sound abstraction, fixpoint computation, relation between abstract and concrete semantics | Soundness alone does not imply exactness; retain unknown/spurious alarms |
| Clarke et al., **Counterexample-Guided Abstraction Refinement**, CAV 2000 ([DOI](https://doi.org/10.1007/10722167_15), [author repository](https://doi.org/10.1184/R1/6604547)) | Refine the model only when a counterexample exposes a missing distinction | Splitting classes after sampled disagreements is only CEGAR-inspired until soundness obligations are supplied |
| Jacobs & Sakr, **Analyzing Guarded Protocols: Better Cutoffs, More Systems, More Expressivity**, 2017 ([preprint](https://arxiv.org/abs/1707.01369)) | Small-counterexample/cutoff proof structure | Protocol-specific bounds cannot be reused as C++ depth bounds |
| Boyapati, Khurshid, Marinov, **Korat: Automated Testing Based on Java Predicates**, ISSTA 2002 ([paper](https://web.stanford.edu/class/archive/cs/cs295/cs295.1086/papers/issta02.pdf)) | Independent validity predicate, finitization, pruning, nonisomorphic input generation | Exact within the bound; naming or ordering symmetries need a property-preservation argument |
| Cobleigh, Giannakopoulou, Pasareanu, **Learning Assumptions for Compositional Verification**, TACAS 2003 ([related technical report](https://ntrs.nasa.gov/citations/20030017771)) | Assume-guarantee summaries and explicit environment obligations | Nested types are substitutable only in contexts proved to respect the summary |
| Rothermel & Harrold, **A Safe, Efficient Regression Test Selection Technique**, TOSEM 1997 ([paper](https://www.cs.purdue.edu/homes/xyzhang/spring07/Papers/p173-rothermel.pdf)) | Old/new graph comparison and conservative change-impact selection | Safety is relative to the existing tests and analysis assumptions |
| Kuhn, Kacker, Lei, **Practical Combinatorial Testing**, NIST SP 800-142, 2010 ([publication and tools](https://csrc.nist.gov/pubs/sp/800/142/final)) | Constrained covering arrays and t-way coverage; evaluate ACTS before implementing another selector | Empirical interaction strength is not a theorem excluding higher-order faults |
| Lopes et al., **Provably Correct Peephole Optimizations with Alive**, PLDI 2015 ([paper](https://www.microsoft.com/en-us/research/publication/provably-correct-peephole-optimizations-alive/)) | Small rule language, solver obligations, counterexamples and generated implementation | LLVM rewrite semantics are not ABI compatibility semantics |
| Yang et al., **Finding and Understanding Bugs in C Compilers**, PLDI 2011 ([paper](https://www.flux.utah.edu/paper/yang-pldi11/)) | Valid generation, differential compiler checks and unusual feature combinations | Cross-tool agreement is evidence, not an independent oracle or completeness proof |

## Work packages and acceptance criteria

### R1 — Independent obligation inventory

Build a machine-readable inventory from selected language and ABI rules, not the
operator registry. Separate source/API, binary/ABI and deployment obligations.
Record consumer use (pointer, by-value, inheritance, inline instantiation),
configuration conditions and interactions. Link current operators and formal
fragments to entries; preserve entries with no implementation.

**Done when:** every in-scope entry has its specification reference, conditions,
observation, generating mechanism or explicit gap, and required evidence. A
small product's extracted contract can be mapped to the inventory with unknowns
listed. An independent review examines missing mechanisms and compositions.

### R2 — Exact reduction for scalar-layout suffixes

Start with one inserted scalar field in ordinary sequential layout. The inserted field and all common
suffix fields have size = alignment in {1,2,4,8}. Observe only whether each
suffix field moves, not total size, argument classification or API type identity.

Candidate summary: `(old_cursor mod 8, new_cursor - old_cursor)`. Insertion plus
padding gives a nonnegative initial displacement at most 15; subsequent alignment
keeps it at most 16. Translation by a multiple of 8 commutes with every permitted
alignment. These are candidate induction premises for arbitrary finite suffixes.

A preliminary local pilot reported 136 reachable states, 544 transitions, 58
minimized output classes, 2,796,192 concrete bounded sequences and 1,088 GCC
struct-pair probes with no disagreement. Twenty arithmetic obligations were
checked by Z3 over unbounded integers. These numbers are **exploratory**, not a
checked-in coverage floor or a proof of abicheck. Publish scripts, environment,
input hashes and receipts before using them as reproducible paper evidence.

**Done when:** Lean checks initialization, transition preservation and observation
preservation, then their induction over an arbitrary suffix, without `sorry` or
new axioms. Reuse existing layout semantics or prove correspondence to it. Export
representatives and compare actual compiler probes and checker findings. Include
negative controls for omitted residue, mistaken displacement bounds and errors
triggered only by long concrete records. State exactly which layer each control tests.

**Stop/refine if:** the summary is insufficient or realization disagrees with the
model. A counterexample is a useful result; never redefine scope silently to hide it.

### R3 — Composition and additional fragments

Investigate enum propagation, ABI argument/return classification and ordinary
nested layout. For each, state summaries and allowed parent contexts first.
Prove congruence under those contexts before claiming arbitrary nesting.
Packing, bit-fields, unions, inheritance and multiple simultaneous edits are
separate extensions with explicit obligations, not automatically covered cases.

**Done when:** at least two additional families have a reproducible bounded result,
and at least one has a proved reduction or an explicit counterexample showing why
it needs a richer summary. Avoid a universal C++ cutoff claim.

### R4 — Product profile and safe selection

Use the old and new contract/dependency graphs to identify affected obligations.
Unknown edges or missing extraction evidence cause conservative retention or an
explicit unknown, never automatic exclusion. Start with a simple C library and a
bounded public surface of oneDAL. Add backend/CPU axes only where they change the
contract or an explicitly selected behavioral/performance property.

**Done when:** the report states modeled, supported, validated and unknown
obligations; the proposed selection is checked against a full bounded baseline;
new-dependency and missing-edge controls fail unsafe selectors. Compare with
all-tests, existing tier selection and constrained t-way baselines. Preserve
consumer context, compiler versions and evidence provenance in every result.

### R5 — Cost and validation study

Measure generation, build, extraction, comparison, oracle execution and selection
separately. Include memory and selected-case counts. Repeated measurements need
fixed environments and concurrency records; batching and caching gains must not
be attributed solely to mathematical reduction.

Evaluate real regression cases where available, artificial mutants and held-out
large/deep cases separately. A mutation score is not a real-world correctness
probability. A statistical bound needs a declared sampling distribution and
independence assumptions; generator output is not automatically independent.

**Done when:** a reader can reproduce cost/coverage tradeoffs and identify the
trust assumptions. Report failures and exclusions alongside successful reductions.

## Tools and trust boundaries

- **Lean:** induction, exact quotient/congruence and completeness theorems. Keep
  the existing formal toolchain unless an arithmetic requirement justifies a change.
- **Z3:** counterexample search and arithmetic obligations; distinguish bounded
  exploration from unbounded solver checks and retain solver-trust assumptions.
- **TLA+/TLC:** bounded safety checks for selection/execution/receipt lifecycle,
  such as unknown never becoming a clean result. Not the main layout proof tool.
- **GCC/Clang and consumers:** realization and observation checks, with compiler
  differences classified rather than voted away.
- **abiforge adapters:** implementation conformance; no accidental dependency on
  a checker's result when defining the expected result.

## Scope, effort and intermediate deliverables

Planning estimates for one or two experienced contributors, not commitments:

| Milestone | Rough effort | Independently useful result |
|---|---|---|
| R1 inventory | 1–2 person-weeks | Coverage profile with named gaps |
| R2 mechanized pilot and integration | 2–4 person-weeks | One exact reduction with implementation-transfer limits |
| R3 additional families | 4–8 person-weeks | Evidence that the approach generalizes, plus counterexamples |
| R4 product selection | 3–6 person-weeks | Conservative test guidance and measured product relevance |
| R5 evaluation and paper | Overlaps other packages | Reproducible tradeoff study; focused paper target of roughly 2–4 calendar months |

Full modern-C++ semantics, all ABI variants and verified extraction are not this
paper's deliverables. Multiple inheritance, templates/constraints and cross-ABI
composition may each require separate research. Assess the existing Coq model
before estimating a modern port.

Useful results can ship before a general proof: a reviewed scope inventory,
bounded completeness receipts, proved local rules, conservative selection relative
to a suite, interaction-coverage curves, reproducible negative controls and
product-specific unsupported-feature profiles. Label each with its own guarantee.

## Tracking

- [ ] R1 inventory schema and independent review
- [ ] R2 pilot scripts and receipts published
- [ ] R2 Lean induction and model correspondence
- [ ] R2 compiler/checker integration and mutation controls
- [ ] R3 second and third fragment experiments
- [ ] R4 real-product mapping and conservative selector
- [ ] R5 repeatable cost study and paper claims audit

The next implementation PR should publish R2's proof, executable reproduction and
negative controls together. It must not lower an existing test tier's coverage
floor or claim a production speedup before the comparison study is complete.

## R2 follow-up measurements (pinned exploratory run)

Measured against b0b8793989c150a5b05f48e4e999a7df4219365a on Linux x86-64,
GCC 14.2, C11 ordinary scalar structs. This fragment supplies a foundation for
C++ work; it does not measure coverage of the entire C++ language.

| Evidence route | Pair instances | Common member offsets | Offset mismatches |
|---|---:|---:|---:|
| ELF + DWARF | 3,981 | 19,678 | 0 |
| Stripped ELF + CastXML headers | 1,293 | 10,030 | 0 |

Suites overlap. Executed offsetof probes supplied expected offsets; the harness
checked both extraction and exact findings, including unchanged members. Identity
controls reported no record findings. Size/alignment/addition findings were
recorded separately: absence of an offset change is not overall ABI compatibility.
Four header suites also passed through the actual abiforge snapshot/answer adapter;
its verdict and kind sets matched the public CLI. Supplementary Clang call/reference
graphs were unavailable; only declaration graphs were collected.

The exploratory Lean 4.15.0 proof checks trace preservation for arbitrary finite
suffixes in the specified scalar layout model. Reachable state enumeration gives
136 states and 544 transitions. This proves the model's moved/not-moved abstraction,
not the implementation of GCC or abicheck. Exact offset agreement above is empirical.

Mutation experiments expose the implementation-proof gap: 544 transition witnesses
detected all 544 injected output flips but only 104/544 specified successor faults.
Adding a byte continuation detected all 544 of that successor family. Neither
short suite detected an artificial fault triggered only after eleven fields; longer
held-out cases did. These are injected mutants, not discovered abicheck bugs.

For eight prefix residues, four insertions and suffix length at most d, raw cases
number 32 * sum(4**n for n in range(1, d+1)): 2,688 at d=3 and 2,796,192 at d=8.
Do not turn this count ratio into a checker speedup: horizons and implementation
coverage differ. The transferable result is the method of proving a sufficient
state before selecting representatives.

The proof/harness/receipts remain exploratory artifacts pending the R2 implementation
PR; tracking boxes above deliberately remain open. Next test nested records and
arrays, including size and alignment in the observable contract. An inner size
change repeated by an array may invalidate the scalar displacement bound.

## Nested-array counterexample and reproducible probe


From the repository root, create `research/layout-cutoff-pilot/nested/`, save the Python block below as `run.py` there, and run `python3 research/layout-cutoff-pilot/nested/run.py`.
The script generates C11 in a temporary directory, compiles it with GCC, executes
the probe, and writes `results.json`. The JSON records the compiler, target,
counts by array length, and concrete witnesses. The ground truth comes from
compiled `sizeof`, `_Alignof`, and `offsetof` expressions. The Python model
separately computes placement, record padding and array stride.

On GCC 14.2.0 (x86_64-linux-gnu), all 55,296 observations agreed across 3,072
pairs. The matrix crosses two original scalar sizes and an inserted scalar
size (each from 1, 2, 4, 8), three insertion positions, eight array lengths
(1, 2, 3, 4, 8, 16, 32, 64), and two tail sizes (1 and 8). The enclosing
record has a byte prefix, the array, and the scalar tail.

The scalar proof in exploratory LayoutCutoff.lean proof preserves a
cursor displacement of at most 16 for an unchanged scalar continuation.
That state invariant cannot carry over to an enclosing layout with a resized
array element. With the following inner definitions, common member offsets
and alignment stay fixed, while the inner size increases from 16 to 24 bytes.

~~~c
struct Old { uint8_t a; uint64_t b; };
struct New { uint8_t a; uint64_t b; uint8_t added; };
~~~

With three elements, both arrays begin at offset 8. The byte tail moves from
56 to 80 (24 bytes). Its shift for any representable positive length N under
this layout model is 8*N. Separately, a change of inner alignment plus record
padding can exceed 16 even at length 1. In the generated matrix, inserting
uint64_t between two byte members changes inner size from 2 to 24 and moves
the outer byte tail by 29 bytes.

For a fixed grammar with finite bounds on lengths and depth, an exact model can
retain each side's size and alignment and use size times length when composing
arrays. If lengths are symbolic, 8*N shows why exact numeric displacement
requires a symbolic quantity or a bound that depends on the length. This
counterexample leaves open smaller finite abstractions for Boolean observations
such as moved versus unchanged. The experiment checks ordinary sequential
records with one level of nesting, one insertion, and a single compiler/target.
It supplies no checker coverage measurement or mechanized aggregate proof.

The following is the source for `nested/run.py`. It requires GCC and Python.

```python
"""Compare ordinary aggregate layout against executed C11 compiler probes."""
import argparse
from itertools import product
import json
from pathlib import Path
import subprocess
import tempfile

SCALARS = {1: "uint8_t", 2: "uint16_t", 4: "uint32_t", 8: "uint64_t"}
COUNTS = (1, 2, 3, 4, 8, 16, 32, 64)


def align(cursor, alignment):
    return (cursor + alignment - 1) // alignment * alignment


def record(fields):
    cursor = 0
    offsets = {}
    alignment = max(a for _, _, a in fields)
    for name, size, a in fields:
        offsets[name] = align(cursor, a)
        cursor = offsets[name] + size
    return align(cursor, alignment), alignment, offsets


def run(gcc):
    declarations = ["#include <stdint.h>", "#include <stddef.h>",
                    "#include <stdio.h>", "#include <limits.h>",
                    '_Static_assert(CHAR_BIT == 8, "byte width");']
    for size, ctype in SCALARS.items():
        declarations.append(
            f'_Static_assert(sizeof({ctype}) == {size} && '
            f'_Alignof({ctype}) == {size}, "scalar layout");'
        )
    probes, cases = [], []
    for first, second, inserted, pos, count, tail in product(
        SCALARS, SCALARS, SCALARS, range(3), COUNTS, (1, 8)
    ):
        case = len(cases)
        expected = []
        for side in ("old", "new"):
            members = [("a", first), ("b", second)]
            if side == "new":
                members.insert(pos, ("added", inserted))
            inner, outer = f"I{case}_{side}", f"O{case}_{side}"
            fields = " ".join(f"{SCALARS[s]} {name};" for name, s in members)
            declarations.extend([
                f"struct {inner} {{ {fields} }};",
                f"struct {outer} {{ uint8_t prefix; struct {inner} items[{count}];"
                f" {SCALARS[tail]} tail; }};",
            ])
            size, alignment, offsets = record([(name, s, s) for name, s in members])
            osize, oa, oo = record([
                ("prefix", 1, 1), ("items", size * count, alignment),
                ("tail", tail, tail),
            ])
            expressions = [
                f"sizeof(struct {inner})", f"_Alignof(struct {inner})",
                f"offsetof(struct {inner}, a)", f"offsetof(struct {inner}, b)",
                f"sizeof(struct {outer})", f"_Alignof(struct {outer})",
                f"offsetof(struct {outer}, items)", f"offsetof(struct {outer}, tail)",
                f"offsetof(struct {outer}, items[{count - 1}].b)",
            ]
            expected.append([size, alignment, offsets["a"], offsets["b"], osize,
                             oa, oo["items"], oo["tail"],
                             oo["items"] + (count - 1) * size + offsets["b"]])
            probes.append('printf("' + " ".join(["%zu"] * len(expressions))
                          + '\\n", ' + ", ".join(expressions) + ");")
        cases.append(([first, second, inserted, pos, count, tail], expected))

    with tempfile.TemporaryDirectory() as temporary:
        source = Path(temporary) / "probe.c"
        binary = source.with_suffix("")
        source.write_text("\n".join(declarations + ["int main(void) {"] + probes + ["}"]))
        subprocess.run([gcc, "-std=c11", "-pedantic-errors", "-O0",
                        str(source), "-o", str(binary)], check=True)
        rows = [list(map(int, line.split())) for line in
                subprocess.check_output([binary], text=True).splitlines()]

    assert len(rows) == 2 * len(cases) and all(len(row) == 9 for row in rows)
    by_count = {}
    witness = None
    repetition_witness = None
    mismatches = 0
    for index, (inputs, expected) in enumerate(cases):
        old, new = rows[2 * index:2 * index + 2]
        mismatches += sum(a != b for actual, model in zip((old, new), expected)
                          for a, b in zip(actual, model))
        count = inputs[4]
        stats = by_count.setdefault(count, dict(pairs=0, array_gap_gt_16=0,
                                                tail_gap_gt_16=0, max_tail_gap=0))
        array_gap = count * (new[0] - old[0])
        tail_gap = new[7] - old[7]
        stats["pairs"] += 1
        stats["array_gap_gt_16"] += array_gap > 16
        stats["tail_gap_gt_16"] += tail_gap > 16
        stats["max_tail_gap"] = max(stats["max_tail_gap"], tail_gap)
        if array_gap > 16 and tail_gap > 16 and (
            witness is None or (count, old[0], new[0]) < tuple(witness["rank"])
        ):
            witness = dict(rank=[count, old[0], new[0]], inputs=inputs,
                           old=old, new=new, array_gap=array_gap, tail_gap=tail_gap)
        if (old[1] == new[1] and 0 < new[0] - old[0] <= 16
                and array_gap > 16 and tail_gap > 16
                and (repetition_witness is None or
                     (count, old[0], new[0]) < tuple(repetition_witness["rank"]))):
            repetition_witness = dict(
                rank=[count, old[0], new[0]], inputs=inputs, old=old, new=new,
                array_gap=array_gap, tail_gap=tail_gap,
            )
    return dict(
        compiler=subprocess.check_output([gcc, "--version"], text=True).splitlines()[0],
        target=subprocess.check_output([gcc, "-dumpmachine"], text=True).strip(),
        input_order=["first_size", "second_size", "inserted_size",
                     "insertion_index", "array_length", "tail_size"],
        observation_order=["inner_size", "inner_alignment", "inner_a", "inner_b",
                           "outer_size", "outer_alignment", "array_offset",
                           "tail_offset", "last_element_b"],
        pairs=len(cases), observations=len(rows) * 9, mismatches=mismatches,
        max_inner_size_gap=max(rows[i+1][0]-rows[i][0] for i in range(0,len(rows),2)),
        by_count=by_count, witness=witness, repetition_witness=repetition_witness,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gcc", default="gcc")
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results.json"))
    args = parser.parse_args()
    results = run(args.gcc)
    args.out.write_text(json.dumps(results, indent=2) + "\n")
    raise SystemExit(bool(results["mismatches"] or not results["repetition_witness"]))

```

## R3: Boolean array-tail observation admits finite length representatives

For a fixed old/new element-layout pair, let S0,S1 be its sizes, A0,A1
its alignments, P the common prefix length, T the common scalar tail alignment,
and N the common positive array length. Assume ordinary layout, alignments in
{1,2,4,8}, no packing/overalignment and no arithmetic overflow. The observed offset is

`tail_i(N) = alignUp(alignUp(P, Ai) + N * Si, T)`.

**Claim (mathematical argument with solver-checked arithmetic lemmas):** for the
single Boolean observation `tail_0(N) != tail_1(N)`, lengths 1 through 15 suffice
as representatives of all positive lengths for each fixed layout pair.

- When S0=S1, replacing N with `1+(N-1)%8` preserves equality: both inputs to
  final alignment decrease by the same multiple of 8, which is divisible by T.
- When S0 differs from S1, replace N by `min(N,15)`. For N>=15 the larger-size
  operand exceeds the other before final rounding by at least N-7>=8. Prefix
  alignment can alter their difference by at most 7. Rounding to T<=8 cannot
  erase a gap of 8, so the two tail offsets are necessarily different.

This is a sufficient bound, not a minimality claim. Negative size changes are
handled by exchanging old and new. Exact offsets remain unbounded; this reduction
preserves only equality. It is not a proof that an arbitrary checker has no bugs
that depend on large lengths, and does not cover leaf fields, total size, calling
conventions, changed tail types or unequal old/new array lengths.

Experiment: 6,144 insertion/prefix/tail profiles, 1,591,296 Boolean comparisons
(lengths 1..256 plus 1024, one million and one billion), zero counterexamples.
A separate compiled sample used 2,304 pairs with lengths 7,15,16,31,255,1024:
41,472 sizeof/alignof/offsetof observations matched GCC 14.2 on x86-64. These
compiled observations check the arithmetic model, not abicheck detection.
Z3 5.4.1 returned UNSAT for the negations of 13 supporting arithmetic lemmas
(rounding slack, separation, translation for four alignments; positive size gap).
The full aggregate theorem has not yet been mechanized in Lean.

Reproduction: save the previous nested probe as `nested/run.py` and the script
below as its sibling `array-boolean/run.py`, then run the latter. It writes
`array-boolean/results.json`. Only Python, GCC and z3-solver are required.

```python
"""Finite length representatives for the offset of the first field after an array."""
import importlib.util, itertools, json
from pathlib import Path
import z3
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('nested',HERE.parent/'nested/run.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def up(x,a): return (x+a-1)//a*a
def tail(p,s,a,n,t):return up(up(p,a)+n*s,t)
checks=0; bad=[]; profiles=0
for first,second,insert,pos,p,t in itertools.product((1,2,4,8),(1,2,4,8),(1,2,4,8),range(3),range(8),(1,2,4,8)):
 old=[('a',first,first),('b',second,second)];new=old.copy();new.insert(pos,('added',insert,insert))
 so,ao,_=m.record(old);sn,an,_=m.record(new);profiles+=1
 for n in list(range(1,257))+[1024,1000000,1000000000]:
  representative=(n-1)%8+1 if so==sn else min(n,15)
  moved=tail(p,so,ao,n,t)!=tail(p,sn,an,n,t)
  predicted=tail(p,so,ao,representative,t)!=tail(p,sn,an,representative,t)
  checks+=1
  if moved!=predicted:bad.append([first,second,insert,pos,p,t,n,representative])
# Solver checks the sufficient inequalities, independently of concrete profiles.
obligations=[]
def prove(name,assumptions,claim):
 solver=z3.Solver();solver.set(timeout=10000);solver.add(*assumptions,z3.Not(claim));r=solver.check()
 obligations.append({'name':name,'negated_claim':str(r)})
 assert r==z3.unsat,(name,r)
x,y,n,d=z3.Ints('x y n d')
for a in (1,2,4,8):
 rounded=lambda v:((v+a-1)/a)*a
 prove('rounding_slack_'+str(a),[x>=0],z3.And(rounded(x)-x>=0,rounded(x)-x<=7))
 prove('separation_'+str(a),[x>=0,y>=x+8],rounded(y)>rounded(x))
 prove('translation_'+str(a),[x>=0,n>=0],rounded(x+8*n)==rounded(x)+8*n)
prove('positive_size_gap',[n>=15,d>=1],n*d-7>=8)
# Additional compiled sample: same generator, lengths outside prior short corpus.
m.COUNTS=(7,15,16,31,255,1024)
compiled=m.run('gcc')
assert not compiled['mismatches']
result={'profiles':profiles,'boolean_checks':checks,'counterexamples':bad,'z3':z3.get_version_string(),'obligations':obligations,'compiled':compiled,'representative_rule':'same element size: 1+(N-1)%8; different element size: min(N,15)','scope':'first scalar tail offset; identical prefix length and tail alignment; element alignments divide 8; positive N; ordinary layout; no packing or overflow'}
(HERE/'results.json').write_text(json.dumps(result,indent=2)+'\n')
assert not bad
print(json.dumps({k:v for k,v in result.items() if k not in ('compiled','obligations')},indent=2))
print('compiled pairs',compiled['pairs'],'observations',compiled['observations'])

```

## R3 extension: a vector of observations needs data-dependent representatives

The 1..15 rule is specific to the tail-offset observation. Expanding to arbitrary
old/new element changes and observing the last element's common field yields a
counterexample (this is a field reorder/array resize, not just the earlier insertion):

```c
struct Old { char pad[100]; char x; }; // size 101
struct New { char x; char pad[101]; }; // size 102
```

For arrays starting at zero, the last x has offset difference N-101. It differs
at N=15 but is equal at N=101. GCC confirmed old/new offsets 10200/10200 at 101;
at 100 they are 10099/10098, and at 102 they are 10301/10302. The enclosing
structure remains incompatible (its size differs); equality of this one offset
must not be interpreted as overall compatibility. Replacing 100 with K moves
the equality to N=K+1: no universal small maximum test length covers this family.

A finite **number of data-dependent representatives** is still possible for the
specified vector. For fixed element summaries, prefix and tail, partition N as
r+8*k, r in 1..8, k>=0. Each numeric observation is affine in k because every
rounding alignment divides 8. Therefore its old/new difference is b+d*k.
A nonconstant difference has at most one integer nonnegative root; a constant
one is either always zero or never zero. For each residue select all such roots
and one non-root. This preserves the whole vector of equality/inequality bits.
For m observations, 8*(m+1) representatives suffice (not necessarily minimally).
Their numeric lengths can be arbitrarily large; this is not a uniform depth cutoff.

The script below checks seven observations: element stride/alignment, array start,
tail offset, enclosing size, first-element field offset and last-element field
offset. Across 1,513 summary profiles and 391,867 sampled lengths, all affine
identities and representative-vector comparisons passed. Each comparison has
seven components. At most 15 representatives were selected in this sample; the
proved-by-argument upper bound is 64 for seven observations. Summary profiles
include arithmetic layouts not all instantiated as C definitions. Independently,
seven compiled counterexample lengths agreed with model offsets and outer sizes.
This is not another 391,867 compiler/checker runs.

Scope: one-dimensional arrays, one common byte field, fixed old/new layout
summaries, equal positive N and common prefix/tail, ordinary alignments dividing
8, no overflow/packing. All internal fields, variable array indices, multidimensional
arrays, inheritance and checker implementation conformance remain out of scope.
The affine argument is not yet a mechanized Lean theorem. Next connect this
selector to actual abiforge pairs and audit predictions against public checker
findings, retaining long controls for implementation bugs.

Self-contained reproduction: save as `array_vector.py`, run with Python and GCC.
It writes `vector-results.json` beside the script.

```python
"""Symbolic residue representatives for a vector of aggregate-layout equalities."""
import itertools,json,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
def up(x,a):return (x+a-1)//a*a
def obs(s,a,o,p,t,n):
 start=up(p,a);tail=up(start+n*s,t)
 return [s,a,start,tail,up(tail+t,max(a,t)),start+o,start+(n-1)*s+o]
def diff(pair,n):
 old,new,p,t=pair
 return [y-x for x,y in zip(obs(*old,p,t,n),obs(*new,p,t,n))]
def bits(pair,n):return [x!=0 for x in diff(pair,n)]
def reps(pair):
 result={}
 for r in range(1,9):
  b=diff(pair,r);d=[y-x for x,y in zip(b,diff(pair,r+8))]
  roots={-x//s for x,s in zip(b,d) if s and (-x)%s==0 and -x//s>=0}
  # Every non-root has the same equality vector; include one non-root.
  other=0
  while other in roots:other+=1
  result[r]={'base':b,'slope':d,'roots':sorted(roots),'other':other}
 return result
checks=0;affine_checks=0;maximum=0
# Summaries are valid layout arithmetic inputs, not all generated C type definitions.
layouts=[(s,a,o) for a in (1,2,4,8) for s in range(a,33,a) for o in (0,s-1)]
# Deterministic cross-section including arbitrary offset moves, size increases/decreases.
pairs=[(layouts[i],layouts[j],p,t) for i in range(0,len(layouts),7) for j in range(0,len(layouts),9) for p in (0,1,7) for t in (1,8)]
witness=((101,1,100),(102,1,0),0,1);pairs.append(witness)
for pair in pairs:
 table=reps(pair);maximum=max(maximum,sum(len(x['roots'])+1 for x in table.values()))
 for n in list(range(1,258))+[1024,1000000]:
  r=(n-1)%8+1;k=(n-r)//8;v=table[r]
  assert diff(pair,n)==[b+k*d for b,d in zip(v['base'],v['slope'])]
  affine_checks+=1
  selected=k if k in v['roots'] else v['other']
  assert bits(pair,n)==bits(pair,r+8*selected)
  checks+=1
# Independently compile the counterexample at and around its late equality.
source=['#include <stddef.h>','#include <stdio.h>',
 'struct Old { char pad[100]; char x; };','struct New { char x; char pad[101]; };','int main(void){']
lengths=(1,15,16,100,101,102,1000)
for n in lengths:
 source += [f'struct O{n} {{struct Old a[{n}];char tail;}};',f'struct N{n} {{struct New a[{n}];char tail;}};',f'printf("{n} %zu %zu %zu %zu\\n",offsetof(struct O{n},a[{n-1}].x),offsetof(struct N{n},a[{n-1}].x),sizeof(struct O{n}),sizeof(struct N{n}));']
source+=['return 0;}']
with tempfile.TemporaryDirectory() as tmp:
 c=Path(tmp)/'probe.c';exe=Path(tmp)/'probe';c.write_text('\n'.join(source))
 subprocess.run(['gcc','-std=c11',str(c),'-o',str(exe)],check=True)
 rows=[list(map(int,line.split())) for line in subprocess.check_output([str(exe)],text=True).splitlines()]
for n,old,new,os,ns in rows:
 before,after,p,t=witness
 expected_old=obs(*before,p,t,n);expected_new=obs(*after,p,t,n)
 assert (old,new,os,ns)==(expected_old[6],expected_new[6],expected_old[4],expected_new[4])
assert bits(witness,15)[6] and not bits(witness,101)[6]
result={'profiles':len(pairs),'vector_checks':checks,'affine_vector_checks':affine_checks,'observations_per_vector':7,'max_selected_lengths':maximum,'counterexample_compiler_rows':rows,'counterexample_columns':['N','old_last_x','new_last_x','old_size','new_size'],'compiler':subprocess.check_output(['gcc','--version'],text=True).splitlines()[0],'observation_order':['stride','element_alignment','array_start','tail_offset','outer_size','first_field_offset','last_field_offset'],'scope':'ordinary one-dimensional arrays, fixed old/new element summaries, same P/T/N, alignments divide 8, integer arithmetic, one common byte field'}
(HERE/'vector-results.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))

```

## R3 public-checker experiment: dense versus selected lengths

At pinned b0b8793989c150a5b05f48e4e999a7df4219365a, GCC 14.2 C11 ELF/DWARF,
four concrete profiles were compared: late indexed-offset cancellation, identity,
eight-byte growth and one-byte growth. The dense domain is N=1..128 per profile.
The selector retained 35 pairs from the same domain versus 512 dense pairs,
preserving each profile's seven-bit model equality-vector coverage.

| Suite | Pairs | Direct offset checks | Size checks | Local wall seconds |
|---|---:|---:|---:|---:|
| Dense | 512 | 1,536 | 1,024 | 9.59 |
| Selected | 35 | 105 | 70 | 3.62 |

For scoped direct properties, both suites had zero missing, unexpected,
wrong-valued or duplicate findings. Dense offsets: 512 changed / 1,024 unchanged;
selected: 36 / 69. Dense sizes: 768 changed / 256 unchanged; selected: 54 / 16.
The direct offset projection is inner x plus outer items/tail; other fields and
finding kinds are deliberately outside its denominator. Independent executed
GCC probes supply all expected numeric values. Neither aggregate verdict nor
agreement between two checker runs serves as ground truth.

First/last indexed offsets reconstructed from dump facts plus fixture N matched
2,048 dense and 140 selected side-observations. These are derived values, not
standalone public compare findings. Element alignment was unknown in all 1,024
and 70 side-records respectively: this lane does NOT establish all seven
observations through checker evidence. No alignment is imputed from equality.

The 14.6x pair-count reduction is empirical for these four profiles. Wall time
was a single batched run (about 2.65x), not a benchmark or universal improvement.
Both libraries contain all cases in their suite. Compiler probes agree with the
model; actual checker implementations still require held-out long-input testing.
No real abicheck defect was found by these scoped checks. N=101 is retained in
the selected late-cancellation profile; equal indexed offsets do not make the
whole changed structure ABI-compatible.

See [the executable experiment](abiforge-array-checker-experiment.md) for scripts
and machine-readable receipts. Next close the missing alignment evidence with a
header-backed lane, extend to more edit families, and mechanize the selector's
correspondence rather than inferring implementation correctness from these runs.

## Whole-profile scope accounting

The [P0 ABI inventory](abiforge-abi-inventory.md) defines a first fixed profile,
40 local obligation families and 12 initial interactions. Its 208 fixture-role
slots are a pilot budget, not a completeness estimate. It separates this backlog
from checker ChangeKinds and from already-proved local representative counts.

## Lowering the language and compiler-option upper bounds

Track the observation and unit of work for each bound in the
[coverage map](https://github.com/abicheck/abicheck/blob/main/research/standard-space/coverage-map.md). A draft
grammar head and an advertised driver spelling are inventory units. Neither
alone defines a replacement scenario. The C++23 inventory contains 351
grammar heads. The GCC 14.2.0 option inventory contains 1,924 advertised
spellings across the C and C++ front ends and the common driver groups.
The earlier C++ driver inventory recorded 1,889 spellings.

| Work item | Measured full → selected | Decision |
|---|---|---|
| Plain scalar parameter spelling × top-level qualification × parameter naming × diagnostic formatting | 168 → 2 source and frozen-client cases | Schedule both signedness classes. Retain full replay for rule validation. |
| Array parameter adjustment × diagnostic formatting | 48 → 3 source and frozen-client cases | Keep the mutable pointer, pointer-to-const and reference-to-array classes. |
| Function parameter adjustment × diagnostic formatting | 30 → 2 source and frozen-client cases | Preserve the callback argument type. |
| Fixed-int template argument, four literal bases × 256 values | 1,024 → 256 per compiler | Preserve every value. Keep preprocessor and type-deducing contexts separate. |
| M1 template import and two warning switches | 16 → 2 binary comparisons and client runs | Check complete provider bytes before reuse. |
| GCC single-option layout client | 253 → 20 executions | Retain each build and header acquisition. |
| Header and fallback comparisons for the same option sweep | 253 → 253 under exact snapshot identity | Keep separate acquisition modes and finding attribution. |
| Six-axis configuration grid | 64 → 32 joint or 8 separate observations | Select the bound that preserves the consumer's observation. |
| [GCC vector mangling, compatibility alias, visibility and optimization](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-compiler-option-interactions) | 16 → 4 replacement builds, 32 → 8 frozen-client runs and stripped ELF comparisons each | Preserve the four exact export sets, both frozen import outcomes, and the corresponding checker verdicts and attributed findings. |
| [GCC 14.2 ABI version values](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#concrete-gcc-142-abi-version-values) | 1,260 → 4 after verifying every provider's bytes | Preserve each exact ELF input and both clients. Use the full grid for value-specific diagnostics. |
| [GCC RTTI and exception handling](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#rtti-and-exception-handling) | 16 → 4 replacements, client runs and stripped ELF comparisons each | Preserve the typeinfo export, its vtable pointer, and the frozen host's exception outcome. |
| [GCC warning precedence](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#warning-enablement-and-error-promotion) | 20 → 3 replacement attempts | Preserve quiet builds, warning builds, and build rejection, with byte identity across accepted replacements. |
| [GCC x86-64 calling convention and build data](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#x86-64-calling-convention-and-build-data) | 8 → 2 for the frozen call and stripped ELF, 8 → 4 including build findings | Preserve register routing independently from the outgoing frame flag changes. |
| [GCC source prefix maps](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#prefix-map-precedence) | 16 → 6 for direct paths, 9 → 4 through a symlink | Preserve the conjunction of the frozen client's `__FILE__` value and the DWARF source path. |
| [GCC inline visibility and GNU-unique storage](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#inline-visibility-and-gnu-unique-storage) | 32 → 9 with ELF and checker findings, 32 → 3 for storage sharing | Preserve the two loader scopes and distinguish the inline function export, static binding, and protected visibility. |
| [GCC driver stage selection](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#driver-stage-selection) | 65 → 5 ordered command profiles | Preserve each output stage and C++ syntax outcome, then validate the linked continuation with the frozen client and checker. |
| [GCC dependency output and shared linking](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#dependency-output-and-shared-linking) | 587 → 12 ordered command profiles | Preserve exit, primary artifact, depfile destination, prerequisites and the linked client and checker results. |
| [GCC Make rule generation](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#make-rule-generation) | 260 → 49 ordered command profiles | Preserve target quoting, generated prerequisites, phony rules, GNU Make exits and linked ABI results. |
| [GCC intermediate files and assembler transport](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#intermediate-files-and-assembler-transport) | 325 → 25 ordered command profiles | Preserve executed stages, assembly transport, retained outputs and resumed ABI results. |
| [GCC macro definitions and forced headers](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#macro-definitions-and-forced-headers) | 652 → 24 ordered command profiles | Preserve preprocessed tokens, diagnostics, stripped providers, an unchanged client and attributed checker findings. |
| [GCC header search and dependency classification](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#header-search-and-dependency-classification) | 326 → 10 ordered command profiles | Preserve header selection, system dependency classification, provider bytes and attributed ABI results across three source contexts. |
| [GCC header and linker sysroots](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#header-and-linker-sysroots) | 326 → 12 ordered command profiles | Preserve header selection and fallback, GNU ld archive resolution, and ABI observations from both routes. |
| [Concrete GCC 14.2 C++ dialects](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#concrete-gcc-142-c-dialects) | 842 → 14 joint or 2 ABI profiles | Preserve selected macros and GNU syntax acceptance for the joint bound. Preserve exact ELF bytes, both frozen clients and attributed checker findings for both bounds. |
| [GCC explicit C++ features](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#explicit-c-features-and-conversion-diagnostics) | 996 → 32 joint or 2 ABI profiles | Preserve macro and parser results for the joint bound, with exact ELF bytes, frozen clients and attributed findings in both bounds. |
| [GCC permissive conversion and promotion](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#explicit-c-features-and-conversion-diagnostics) | 100 → 3 ordered command profiles | Preserve ordinary errors, promoted errors, and warnings with linked ABI evidence. |
| [GCC x86-64 long-double formats](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#x86-64-long-double-formats) | 326 → 4 ordered command profiles | Preserve format macros, the target rejection, DWARF layout, argument and result locations, frozen client checks and checker findings. |
| [GCC x86 multilib modes](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-multilib-modes) | 512 → 18 ordered build profiles | Preserve assembler and linker mode selection, machine and class, exact ELF, linker rejections, frozen client execution or refusal, and checker findings. |
| [GCC x86 code width and address modes](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-code-width-and-address-modes) | 1,108 → 24 with compiler settings, 1,108 → 17 for artifacts and outcomes | Preserve instruction encodings, GOT relocations, exact ELF, stage-specific refusals, frozen client outcomes and checker findings. |
| [GCC x86 code models and large data](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-code-models-and-large-data) | 1,456 → 79 with compiler settings and macros, 1,456 → 29 for artifacts and outcomes | Preserve large-data placement, text relocations, exact ELF, compiler and link refusals, frozen client outcomes and checker findings. |
| [GCC x86-64 stack options](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-stack-options) | 914 → 78 with compiler settings, 914 → 25 for artifacts and outcomes | Preserve red-zone references and alignment instructions, exact ELF, measured outgoing alignment and stack argument, frozen layout client, and checker findings. |
| [GCC x86-64 call frames and bridge helpers](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-call-frames-and-bridge-helpers) | 1,113 → 48 with compiler settings and warnings, 1,113 → 22 for artifacts and outcomes | Preserve argument placement, frame pointers, register-save helpers, probe link refusals, exact ELF, client outcomes and checker findings. |
| [GCC x86-64 stack checks and page probes](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-stack-checks-and-page-probes) | 1,108 → 665 with compiler settings and warnings, 1,108 → 17 for artifacts and outcomes | Preserve ordered stack-check precedence, guard and interval effects, probe writes, exact ELF, frozen-client and checker results. |
| [GCC x86-64 stack-canary selection](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-stack-canary-selection) | 1,260 → 106 with compiler settings and diagnostics, 1,260 → 8 for artifacts and outcomes | Preserve per-function TLS guard checks, warning promotion and refusals, libc dependency, exact ELF, frozen client and checker findings. |
| [GCC x86-64 canary guard addresses](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-canary-guard-addresses) | 1,486 → 720 with compiler settings, 1,486 → 20 for artifacts and outcomes | Preserve segment and displacement instructions, symbolic relocations, strict-link refusals, configured guard execution, exact ELF and checker findings. |
| [GCC x86-64 split stack and stack limits](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-split-stack-and-stack-limits) | 864 → 32 with compiler settings, 864 → 31 for artifacts and outcomes | Preserve split-stack notes and segment transitions, limit traps, compiler and linker refusals, exact ELF, frozen client and checker findings. |
| [GCC x86-64 CET and LTO agreement](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-cet-and-lto-agreement) | Native 499 → 32 with settings and 499 → 12 for artifacts and outcomes. LTO 162 → 98 with compiler inputs and 162 → 26 for linked artifacts and outcomes. | Preserve selector accumulation, explicit landing pads, GNU feature notes, serialized LTO selectors, agreement diagnostics, exact linked ELF and frozen-client and checker results. |
| [GCC x86-64 indirect branch and return hardening](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-indirect-branch-and-return-hardening) | 1,041 → 512 with compiler settings, 1,041 → 108 for artifacts and outcomes | Preserve register operands and CS-prefixed calls, thunk relocations and resolutions, code-model and CET conflicts, exact ELF and frozen-client and checker results. |
| [GCC x86-64 floating evaluation and x87 returns](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-floating-evaluation-and-x87-returns) | 1,140 → 96 with compiler settings, 1,140 → 20 for artifacts and outcomes | Preserve evaluation macros, x87 and SSE instructions, software helper dependencies, narrow rounding, extended return behavior, exact ELF and checker findings. |
| [GCC x86-64 floating startup controls](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-floating-startup-controls) | 860 → 576 with driver observations, 860 → 258 for artifacts and outcomes, 860 → 6 for runtime and checker outcomes | Preserve startup-object order, initializer arrays, exact ELF, x87 precision, SSE denormal handling, frozen-client results and ABI findings. |
| [GCC x86-64 floating contraction and FMA3](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-x86-64-floating-contraction-and-fma3) | 896 → 110 with compiler settings, 896 → 21 for artifacts and outcomes, 896 → 3 for runtime and checker outcomes | Preserve reported contraction and target macros, emitted FMA3, the `libm` import, exact ELF, fused rounding and ABI findings. |
| [GCC numeric warnings and signed overflow](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-numeric-warnings-and-signed-overflow) | 2,488 → 92 with diagnostics, 2,488 → 13 for artifacts and outcomes | Preserve numeric diagnostic options and multiplicity, severity, compile refusals, exact ELF, signed boundary behavior and ABI findings. |
| [GCC format warnings and bounded formatting](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-format-warnings-and-bounded-formatting) | 2,144 → 204 with diagnostics, 2,144 → 5 for artifacts and outcomes | Preserve JSON diagnostics with source ranges and notes, compilation outcomes, exact ELF, bounded formatter results and ABI findings. |
| [GCC switch warnings and fallthrough](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-switch-warnings-and-fallthrough) | 1,720 → 212 with diagnostics, 1,720 → 5 for artifacts and outcomes | Preserve enum and fallthrough diagnostics, C++ driver messages, exact ELF, dispatch results and ABI findings. |
| [GCC array warnings and allocation thresholds](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-array-warnings-and-allocation-thresholds) | 2,668 → 254 with diagnostics, 2,668 → 5 for artifacts and outcomes | Preserve array bounds, VLA and alloca thresholds, language applicability, exact ELF, frozen client results and ABI findings. |
| [GCC flexible array policy](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-flexible-array-policy) | 1,076 → 42 with diagnostics, 1,076 → 15 for artifacts and outcomes | Preserve local policy overrides, nested-member refusals, exact ELF, object-size results, nominal layouts and ABI findings. |
| [GCC structure packing and pragma scope](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-structure-packing-and-pragma-scope) | 1,474 → 128 with diagnostics, 1,474 → 31 for artifacts and outcomes | Preserve packing and pragma precedence, exact ELF and DWARF layouts, frozen client observations and ABI findings. |
| [GCC enum and wide-character widths](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-enum-and-wide-character-widths) | 1,876 → 285 with diagnostics, 1,876 → 52 for artifacts and outcomes | Preserve diagnostic applicability, hard C declaration errors, exact ELF, enum widths, packet layout, native scalar observations and ABI findings. |
| [Concrete GCC 14.2 C dialects](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#concrete-gcc-142-c-dialects) | 2,342 → 87 with diagnostics, 2,342 → 22 for artifacts and outcomes | Preserve edition and inline macros, option and grammar refusals, exact ELF, frozen imports and attributed checker findings. |
| [GCC x86-64 PIC and PIE](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#x86-64-pic-and-pie) | 592 → 15 joint command profiles | Preserve macros, actual data relocations, linker rejection, output type and execution, and frozen shared clients with checker results. |
| [GCC x86-64 PLT calls and binding policy](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#x86-64-plt-calls-and-binding-policy) | 325 → 4 joint command profiles | Preserve object and linked relocations, actual binding tags, resolved client calls and checker findings from both binding baselines. |
| [GCC C and C++ global data storage](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#c-and-c-global-data-storage) | 100 → 6 ordered command profiles | Preserve language selection, ELF data placement and duplicate definition handling, plus the frozen client and attributed checker results. |
| [GCC function and data sections with linker garbage collection](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#function-and-data-sections-with-linker-garbage-collection) | 1,625 → 9 ordered command profiles | Preserve object sections, linker removals and roots, exact linked providers, and observed client and checker results. |
| [GCC link-time optimization and the linker plugin](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#link-time-optimization-and-the-gcc-linker-plugin) | 2,125 → 13 ordered command profiles | Preserve native and LTO object bytes, linker and plugin routing, whole-program analysis, exact providers and client and checker results. |
| [GCC LTO compression and partitioning](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#lto-compression-and-partitioning) | 546 → 84 with exact objects, 546 → 4 with decoded IR | Preserve the selected optimization phases, linked ELF, runtime and checker results across all compression levels and partition orders. |
| [GCC LTO phase reports and type mismatch diagnostics](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#lto-phase-reports-and-type-mismatch-diagnostics) | 4,250 → 11 ordered command profiles | Preserve reported phases and statistics, attributed diagnostics, exact linked providers, and the observed client and checker outcomes. |
| [GCC x86-64 TLS models and late loading](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#x86-64-tls-models-and-late-loading) | 425 → 10 ordered command profiles | Preserve TLS relocations and addressing, exact ELF and executable links, concurrent client isolation, late-load behavior and checker findings. |
| [GCC external C++ TLS initialization](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#external-c-tls-initialization) | 50 → 4 ordered command profiles | Preserve frozen weak imports, first-read and provider-controlled values, exact artifacts and directional checker findings. |
| [GCC C++ allocation and deallocation overloads](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#c-allocation-and-deallocation-overloads) | 555 → 30 with macros, 555 → 4 for ABI | Preserve exact provider images, versioned allocator imports, runtime overload arguments and attributed checker findings. |
| [GCC C++ allocation warnings and promotion](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#c-allocation-warnings-and-promotion) | 1,106 → 30 for exact diagnostics, 1,106 → 19 for diagnostic subjects and severity | Preserve compiler acceptance, exact accepted objects and libraries, selected operator routes and checker results. |
| [GCC C++ static lifetime and exception handling](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#c-static-lifetime-and-exception-handling) | 250 → 12 ordered command profiles | Preserve static guard and destructor registration routes, catch-time state, versioned imports, old-client startup and checker attribution. |
| [GCC constant merging and data sections](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-constant-merging-and-data-sections) | 255 → 15 with objects, 255 → 9 for linked observations | Preserve mergeable section properties, exact ELF, frozen pointer observations and checker verdicts. |
| [GCC DWARF type units and debug strings](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-dwarf-type-units-and-debug-strings) | 250 → 26 for exact artifacts, 250 → 8 for layout observations | Preserve section flags and type-unit storage, original and reordered field offsets, frozen client results, and the DWARF-only checker outcomes. |
| [GCC split DWARF and debug compression](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-split-dwarf-and-debug-compression) | 370 → 28 with driver routes, 370 → 12 for artifacts and outcomes | Preserve compiler forwarding, compression codecs, sidecar links and offsets, frozen client results, and checker findings or refusals. |
| [GCC debug levels and DWARF offset widths](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-debug-levels-and-dwarf-offset-widths) | 505 → 32 with compiler settings, 505 → 25 for artifacts and outcomes | Preserve GCC settings, DWARF headers, field offsets and macro presence, exact ELF, frozen client results and checker findings. |
| [GCC DWARF public indexes and strict mode](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-dwarf-public-indexes-and-strict-mode) | 1,000 → 64 with compiler settings, 1,000 → 39 for artifacts and outcomes | Preserve public-index references and kinds, anonymous DIE descriptions, macro sections and values, exact ELF, and frozen client and checker outcomes. |
| [GCC aggregate debug filtering](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-aggregate-debug-filtering) | 949 → 17 | Preserve compiler refusals, declaration and layout coverage, exact ELF, and frozen client and checker outcomes. |
| [GCC unused and polymorphic class debug retention](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-unused-and-polymorphic-class-debug-retention) | 500 → 32 with compiler settings, 500 → 16 for artifacts and outcomes | Preserve the queried options, unused DIEs and ELF symbols, key-class layouts, exact bytes, and client and checker outcomes. |
| [GCC variable tracking and DWARF location views](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-variable-tracking-and-dwarf-location-views) | 1,000 → 58 with compiler settings and warnings, 1,000 → 26 for artifacts and outcomes | Preserve local-variable locations and view encodings, exact ELF, client layout observations, and checker findings. |
| [GCC statement frontiers and inline entries](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-statement-frontiers-and-inline-entries) | 1,500 → 132 with compiler settings and warnings, 1,500 → 26 for artifacts and outcomes | Preserve statement and view rows, entry attributes, exact ELF, frozen client observations, and checker findings. |
| [GCC assembler line directives and location views](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-assembler-line-directives-and-location-views) | 1,000 → 92 with compiler settings and warnings, 1,000 → 21 for artifacts and outcomes | Preserve exact assembly and ELF, assembler rejections, line tables, decoded views, and observed client and checker results. |
| [GCC CTF, BTF and CodeView](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-ctf-btf-and-codeview) | 946 → 18 with front-end evidence, 946 → 14 for artifacts and outcomes | Preserve ordered driver refusals, CTF and BTF layouts, DWARF layout availability, exact ELF, frozen client and checker outcomes. |
| [GCC debugger levels, toggles and columns](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-debugger-levels-toggles-and-columns) | 1,435 → 16 with compiler settings, 1,435 → 13 for artifacts and outcomes | Preserve declaration and line columns, layout visibility, exact ELF, and client and checker results. |
| [GCC retired debug formats and VMS](https://github.com/abicheck/abicheck/blob/main/abiforge/README.md#gcc-retired-debug-formats-and-vms) | 516 → 159 with warnings, 516 → 7 for artifacts and outcomes | Preserve ordered warnings, driver and front-end refusals, exact accepted ELF, and client and checker results. |
| Frozen array reads across C17 and C++17 | 288 → 144 executions | Preserve all header comparisons for signedness. |

These domains overlap. Report each denominator separately. Evaluate future
reductions in this order:

1. Extend the measured declarator partition to multidimensional arrays and
   function qualifiers. Keep inner array bounds and callback exception
   specifications explicit. Compare against old typed clients before scheduling
   fewer cases.
2. Review option families against the driver documentation. Give each proposed
   exclusion a concrete value domain, compiler version, diagnostic contract
   and interaction control. Retain unreviewed spellings and value ranges.
3. For checker reductions, identify which snapshot fields the selected detector
   reads and test changes to those fields, evidence availability and attribution.
   Any proposed projection needs a full reference run before it changes scheduling.

### Evidence status after the parameter-grid extension

The multidimensional and callback-exception items now have a full GCC replay
and a finite Lean certificate together with the three earlier parameter grids
(306 → 11). The [map gives the reproduction commands and theorem scope](https://github.com/abicheck/abicheck/blob/main/research/standard-space/coverage-map.md#lean-checked-finite-coverage-of-the-five-c-parameter-grids).
The campaign certificate ledger below records the subsequent kernel checks for
M1, single-option trials, configuration projections and frozen array clients. A checker projection still needs a
detector-specific evidence and attribution argument.

### Campaign certificate ledger

The indirect-pointer extension brings the parameter grid to 348 → 14. The
[coverage map](https://github.com/abicheck/abicheck/blob/main/research/standard-space/coverage-map.md#certificates-for-the-upper-bound-ledger)
links the common reproduction procedure for every upper-bound row above.
The checker input audit retains 253 comparisons. Future reductions of that
count require an independently validated projection of detector inputs.

### Separate budgets for type and fixed-client outcome coverage

The reference, data-member pointer and method-pointer extension exercises
720 additional parameter/flag cells on GCC 14.2 C++23. Across nine families,
schedule 74 canonical declarations for type coverage or 18 cells for the
two observable outcomes per frozen client. The complete reference contains
1,068 cells. Preserve the type budget for changes to type parsing or mangling.
Keep nonnull member-pointer transport and invocation in the existing M3/M4
campaigns. The [coverage map](https://github.com/abicheck/abicheck/blob/main/research/standard-space/coverage-map.md#references-and-pointers-to-members-under-c23)
records the exact factors and replay modes.

The variadic callback extension adds 24 full cells and two canonical types.
The updated type schedule is 76 of 1,092 cells. The existing 18 fixed-client
outcome cases also cover this extension under the measured exit-code projection.
