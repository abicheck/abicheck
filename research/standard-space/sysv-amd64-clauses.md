# AMD64 low-level system information audit

The [clause ledger](sysv-amd64-clauses.csv) indexes one chapter of the
[AMD64 psABI source](https://gitlab.com/x86-psABIs/x86-64-ABI/-/blob/e1ce098331da5dbd66e1ffc74162380bcc213236/x86-64-ABI/low-level-sys-info.tex).
The pinned input is the 2,648-line LF file with SHA-256
`2d42f2ab76b99a3b8456e6bc07e18314e85991119f72db90ca1175328e27b705`.
Section numbers refer to chapter 3. Lines are one-based, inclusive, counted
in the TeX source. Each digest hashes the selected bytes including the last LF.
Several requirements may share a passage, and a single row can describe
several cells of a table with the same premise.

## What is counted

| Section | Mapped | Open | Excluded |
| --- | ---: | ---: | ---: |
| 3.1 Machine interface | 22 | 21 | 6 |
| 3.2 Function calling sequence | 58 | 12 | 4 |
| 3.3 Operating system interface | 0 | 6 | 2 |
| 3.4 Process initialization | 0 | 8 | 14 |
| 3.5 Coding examples | 14 | 10 | 3 |
| 3.6 DWARF definition | 0 | 8 | 0 |
| 3.7 Stack unwind algorithm | 0 | 16 | 0 |
| **204 entries** | **94** | **81** | **29** |

The entries comprise 120 rules, 47 definitions, 8 pieces of advice and
29 examples. These are editorial units. Splitting the register table
further would change the count without adding an ABI failure class.
The [RDI experiment](sysv-integer-excess.md) separates the signed C
int/long parameter from the remaining INTEGER cases on lines 717–721.
This split adds one mapped rule and leaves the other cases open.

* `mapped` identifies an observation in the [rule registry](sysv-boundary-rules.csv).
  Follow its `slot` into the [Lean boundary](../../formal/lean/AbiLean/SysvBoundary.lean).
  A product such as `C2×C1` identifies the interaction to check. It does
  not assert that the product has a theorem, a generator or a detector.
* `open` records missing observations, unresolved target behavior or missing
  extraction and interpretation. A rule ID here is a partial match. An empty
  ID leaves the observation unassigned.
* `excluded` applies only under the row's premise and stated reason. For
  instance, `private-call` requires proving that no address escapes. Local
  linkage alone does not rule out a call through an exported callback.
  Unknown premises must be revisited before using an exclusion.

Across all three statuses, 26 distinct IDs from the 52-rule registry occur.
The registry also covers other specifications. Neither count gives a
denominator for completeness. This audit adds **zero** proved rows at
each of the model, generator and checker levels. The
[obligations](sysv-obligations.csv) track those claims separately.

## Scope and interpretation

Use the [reference execution profile](sysv-boundary.md#reference-execution-profile).
Hold the consumer, process startup implementation, kernel and deployment
fixed while replacing an ELF DSO. Exclusions for the initial stack or
auxiliary vector concern their production at exec. A new requirement on
a supplied value, interposition, a DSO initializer or a child thread can
still change the outcome. The reference smoke test's private search path
and eager binding do not establish general loader behavior.

The baseline instruction contract admits MMX and SSE2. Excluding enabled
AMX or APX state requires checking both endpoints, including target
attributes and assembly. Baseline compilation alone does not remove
wide-vector objects, a function-specific target or a new ISA requirement
from consideration. Verify LP64 with the data model and target macros,
including `__SIZEOF_LONG__` and `__SIZEOF_POINTER__` equal to 8. A replacement
of the wrong ELF class still raises an image admission question.

A concrete interaction starts with a MEMORY return using RDI. Only five GP
argument registers remain. After five INTEGER parameters a mixed INTEGER
and SSE aggregate rolls back into memory, leaving its vector register
available. That can change the next SSE location, the variadic AL bound,
the stack phase and the initial overflow cursor. The relevant clauses are
`result-memory`, `assign-gp`, `rollback`, `frame-align`, `var-al` and
`var-pointers`. Pairwise labels alone cannot establish this whole trace.

Section 3.5 explicitly disclaims normative force at lines 1354–1357.
The exact count in its variadic example does not supersede the upper
bound in lines 792–800. Similarly the example's 16-byte overflow
alignment needs validation for larger alignments. The call-specific
low byte rule at lines 717–723 matters when reading the general boolean
register discussion at lines 265–269.

## Reproducing source checks

From the repository root, pass the downloaded TeX file as the argument.
The modal search covers all 33 matching lines for this snapshot. It is
only a cross-check. It also finds examples and explanatory footnotes,
and misses declarative rules such as FS preservation at line 768.

```sh
curl -fsSL https://gitlab.com/x86-psABIs/x86-64-ABI/-/raw/e1ce098331da5dbd66e1ffc74162380bcc213236/x86-64-ABI/low-level-sys-info.tex -o /tmp/amd64src
python -m abiforge.run.sysv_spec_audit --source /tmp/amd64src
```

## Two local observations that require reconciliation

With GCC 14.2.0, Clang 19.1.7 and GNU ld.bfd 2.44, both compiler runs
returned the constant `-1` in EAX for the signedness probe. The plain
three-bit field in lines 384–389 would have the unsigned range 0 through 7.
Both linked DSOs showed CIE identifier `00000000`, version 1 and
augmentation `zR`. The identifier and the version are separate fields.
Check the applicability of the extension at line 2567 and the ELF frame
format before making a detector reject either encoding.

```sh
(
  dir=$(mktemp -d) || exit 1
  trap 'rm -f "$dir/probe.so" && rmdir "$dir"' EXIT
  for cc in gcc clang; do
    "$cc" --version | head -1
    echo 'struct S { int n:3; }; int result(void){ struct S s={-1}; return s.n; }' |
      "$cc" -std=c17 -O2 -march=x86-64 -fPIC -x c -S -o - - | grep -E 'mov[lq]|ret'
    echo 'int f(void){return 42;}' |
      "$cc" -O2 -fPIC -shared -march=x86-64 -x c - -o "$dir/probe.so" || exit 1
    readelf -wf "$dir/probe.so" | grep -m1 -A5 ' CIE'
  done
)
```

These observations compare a source passage with concrete builds. They do
not supply breaking and preserving two-build controls or evidence minima.

## Outstanding scope

The ledger leaves FS preservation, asynchronous red-zone access, return
storage aliasing, extended ISA selection, floating state inheritance,
DWARF decoding and the unwind contract among the open items. Other
chapters, ELF relocation and TLS semantics, Itanium C++ layout and
runtime rules, linker and loader implementations and their interactions
need independent audits. No proof establishes that the transcription
captures every premise or that every reachable combination reduces to
one of the registered examples. In particular a function can perform
the first violating callback after an arbitrary number of iterations.
A finite alphabet of observations does not bound that trace length.
