# Special members, conversion functions and instantiations

Use the [SysV profile](sysv-boundary.md) and the standard recorded in
each [schedule key](../../formal/fixtures/api_variants.csv). All proofs
below are about models. GCC 14.2 and Clang 19.1.7 on this Linux host
supply native checks. The stripped DSO and public header are the inputs
for the ordinary L2 measurements. The runner builds a fresh program to
check the outcome separately. It never passes the program to the checker.

| Rule and interaction | Lean theorem | Native replay | Principal finding | Old / new | Remaining |
| --- | --- | --- | --- | --- | --- |
| Itanium §5.1.4.3 C1 and C2 × [class.access] | CtorContract.entry_kept, narrowed | measure ctor_access_narrowed | METHOD_ACCESS_CHANGED | L2 / L2 tested | other overloads and inherited access |
| [expr.unary.noexcept] × parameter copy × explicit instantiation | CtorContract.gained, owner_copy | measure ctor_noexcept_change | FUNC_NOEXCEPT_ADDED | L2 / L2 tested | throwing callbacks and defaulted member inference |
| [dcl.fct.def.default] × loss of an out-of-line constructor | CtorInit.defaulted_loses_entry, ctorInit_independent | measure ctor_defaulted | FUNC_REMOVED_ELF_ONLY | L2 / L2 tested | separate C1 and C2 consumers |
| [over.match.list] × viable list overload | CtorInit.list_changes_choice | measure initializer_list_ctor_added | INITIALIZER_LIST_CONSTRUCTOR_ADDED | L2 / L2 tested | general overload ordering |
| [class.conv.fct] × copy initialization | Conversions.added, explicit_added | measure conversion_added and conversion_explicit_added | FUNC_ADDED or CTOR_EXPLICIT_ADDED | L2 / L2 tested | other conversion candidates |
| Itanium §5.1 conversion target × return transport | Conversions.removed, retyped, retyped_accepts | measure conversion_removed and conversion_retyped | FUNC_REMOVED | L2 / L2 tested | alternate exports and aliases |
| [except.spec] × nonvirtual destructor | DtorSpec.preserves, minimum, both_needed | test_destructor_specification | FUNC_NOEXCEPT_ADDED or FUNC_NOEXCEPT_REMOVED | L2 / L2 minimum below | extraction refinement, escaping exceptions |
| [temp.explicit] × static template member | Instantiation.resolves, presence | measure instantiation_added and instantiation_dropped | FUNC_ADDED or removal | L2 / L2 tested | visibility, weak imports and link options |
| Itanium §5.2.6 × ELF GRP_COMDAT × strong import | SysvComdat.emission, witness, preserves, minimum, need_both | test_comdat_reports | INSTANTIATION_MISSING_FROM_BINARY | L0 / L0 minimum below | linker and loader refinement |
| C23 §6.7.3.3 × callback parameter | fixed_byte_callback | test_c23_callback_retarget | ABI_EQUIVALENT_TYPE_CHANGED or TYPEDEF_BASE_CHANGED | L2 / L2 tested | nested callbacks, non-default conventions |

The [variant modules](../../formal/lean/AbiLean/ApiVariants) model one
old client and its rebuild. Except for the two exact reductions below,
the receipts check outcome bounds. They do not certify diagnosis text
or minimal input. For example, adding a list constructor changes which
body a rebuild calls while both original entries still work. Adding
noexcept to a constructor does not make a potentially throwing argument
copy nonthrowing. Neither observation alone demonstrates an ABI break.

## Last copy of a specialization

Fix the SONAME libv.so, the two keys VPool&lt;signed char, I&gt;::take,
default visibility, identical bodies, one provider and no versioning,
interposition, static fallback or alternate lookup scopes. Index 0
is present in every object. A translation unit can also take the
address of index 1. The model maps a list of arbitrary length to whether
any object emits index 1. Each selected weak definition survives once.
The [test](../../tests/test_sysv_instantiation.py) counts it with nm.
The undefined reference from a freshly linked executable is strong.
LD_BIND_NOW makes a missing definition fail at startup. With lazy binding
the first call can expose the same loss. An alternative provider would
require a new lookup analysis.

[SysvComdat](../../formal/lean/AbiLean/SysvComdat.lean) preserves the
existence of an old import that fails and the ordered report with verdict,
exit code, kinds, symbols, descriptions and old and new operands.
Changing only the number or origin of duplicate copies yields no findings.
The binary-only CLI returns UNCONFIRMED in that case and for a pure addition.
This is not evidence of compatibility for arbitrary source consumers.
The three reports are distinguishable. A one-sided observation cannot
separate removal from an unchanged pair with the same visible image.
L0 on each side suffices for the loss. For each side the test links all
four masks of two objects and varies a local revision word across releases.

## Destructor query

Fix C++17, D::~D with an empty body and identical class layout. The implicit
specification takes the conjunction of the subobject facts. The other
three spellings supply true or false explicitly. The
[test](../../tests/test_sysv_dtor_spec.py) uses a scalar member.
The old program retains its compile-time query result. A rebuild can
observe a different result. The comparison distinguishes adding and
removing noexcept and combines unchanged declarations. Its operands
are absent, which the test checks explicitly.

For each fixed revision the four spellings produce byte-identical
stripped images and byte-identical DWARF 4 images. Across revisions a
different function body makes even the preserving pairs distinct.
Holding either side fixed and changing only the hidden declaration
therefore gives the same L0 or L1 input but requires a different report.
The test also drops evidence to 0/0, 1/1, 2/1, 1/2, 0/2 and 2/0.
These arguments establish the minimum within the ELF, debug and header
profiles tested here. They say nothing about throwing through a destructor.

## Matrix replay

Run the two linked tests with pytest -s. Wall times in seconds on the
shared runner include compilation and comparison. The additional weak
evidence checks follow the destructor timer. Timings vary with load.

| C++17 matrix | Full | Representatives | GCC full / reduced | Clang full / reduced |
| --- | ---: | ---: | ---: | ---: |
| COMDAT | 16 | 3 | 13.31 / 8.37 | 20.17 / 5.77 |
| Destructor | 16 | 3 | 17.78 / 11.83 | 31.99 / 8.63 |

Both use precomputed tables exported by Lean. For a fixed template name
the proof can retain literal messages. Permitting arbitrary names produces
unbounded diagnostic operands. Even fixing the names, a library can
branch on an unbounded input sequence and diverge after any tested prefix.
A finite inventory of observations cannot bound that prefix. The schedule
therefore counts concrete variants separately from certified reductions.

## Schedule at 0a1409cfd

The first nine classes contribute 350 new generated rows. Eight add 43
operands each. The destructor carries six scope and standard combinations.
The 48 existing basis cases for the other eight classes run alongside
them. The two instantiation classes add another 46 rows. Their prior
12 basis cases remain. Run from the repository root with fresh files.

```sh
python -m abiforge.run.api_variants measure members.jsonl --jobs 4 --only \
    special_member/ctor_defaulted special_member/ctor_access_narrowed \
    special_member/ctor_noexcept_change special_member/conversion_ \
    special_member/initializer_list_ctor_added special_member/dtor_exception_spec_change
python -m abiforge.run.api_variants measure instances.jsonl --jobs 4 --only template/instantiation_
python -m formal.experiments.proof_coverage --check
python -m abiforge.run.sysv_boundary_audit --summary
```

All 22,437 keys still count. Of the 516 operand cases for the twelve
template edits, 180 select a C dialect. A further 60 would declare a
template with C linkage ([temp.pre]). Four variable templates precede
C++14 (N3651). This leaves 272 candidate template edits including the
46 explicit instantiations above. The scheduler keeps incompatible keys
for reconciliation. Moving one into a different dialect or replacing
a template with an ordinary C wrapper would change the tested statement.

The separate C23 callback fixture fixes the unsigned byte base on both
sides. The compatible retarget keeps the old import and recompiles.
A wider callback argument in the control transports 263 where the old
receiver sees 7. C++ scoped enums have a different rule. Even when an
old binary reads the same integer, C++ can reject a rebuilt assignment.
The C++ scalar tests require a matching indirect type or a measured
trivial one-field specialization with the same storage interpretation.
These comparisons assume ordinary SysV calls without indirect-call
sanitizers, CFI or whole-program type checks. They do not establish
source-language validity of a call through a mismatched function type.

## Reconciliation after the first instantiation measurement

The preceding counts describe commit 0a1409cfd. The [direct base
study](sysv-base-order.md) accompanies the next schedule. Join its
predecessor to the new schedule by (class, operand type) for these 38
classes. Each has 43 operands at strength one. There is exactly one
old and one new row for every such key. The basis rows retain their
full keys. In each checkout, the following prints the operand mapping
in a reproducible order.

```sh
python - <<'PY'
from abiforge.variant_goal import scheduled
for cls, rows in sorted(scheduled().items()):
    for row in sorted(rows):
        if row.type != "-":
            print(row.key)
PY
```

| Construct | Classes | Old infeasible rows | Keys changed |
| --- | ---: | ---: | ---: |
| class | 8 | 120 | 336 |
| inheritance | 7 | 105 | 294 |
| class_virtual | 6 | 90 | 253 |
| template | 12 | 244 | 504 |
| enum_fixed_underlying | 1 | 10 | 39 |
| enum_class | 1 | 15 | 42 |
| inline_function constexpr | 2 | 30 | 82 |
| variable became_inline | 1 | 25 | 42 |
| Total | 38 | 639 | 1,592 |

The previous audit counted 629 conflicts. P0386R2 rules out another
ten pre-C++17 inline variable cases. The C++ constructs require C++
([class.derived], [class.virtual], [dcl.enum], [dcl.constexpr]).
C23 admits fixed underlying enums (N3030). The template restrictions
above apply before the covering search. The search balances the
remaining factor values, so 953 valid combinations also change. Of
these, 44 had receipts, all in the two explicit instantiation classes.
Rerun both classes from scratch. Do not carry evidence by type alone.
C now has 3,863 scheduled instances and C++ has 18,574. All 22,437
positions remain. This preserves coverage of each admissible factor
value in those classes, without claiming preservation of arbitrary
interactions or of the diagnostic for a changed key.

## Inherited members and virtual calls

Run the same measure command with `--only inheritance/ class_virtual/`.
For every edit below, the generator varies 43 operand types. Both sides
supply a stripped DSO and its public header (L2). The native program
compares execution against the original provider, then rebuilds. Only
the two providers and their headers go to the checker.

| Rule | Lean statement | Generated edit | Diagnostic to inspect | Open obligation |
| --- | --- | --- | --- | --- |
| Itanium §2.4 nonvirtual layout | Inheritance.read_at_offset, witness | base_add_nonvirtual, base_remove, base_layout_changed | type_field_offset_changed or base_class_offset_changed | overlapping empty bases |
| Itanium §2.4 virtual placement | Inheritance.shifts, observed | base_add_virtual, base_became_virtual, base_became_nonvirtual | type_field_offset_changed | construction state and virtual diamonds |
| Itanium §2.4 direct order | Inheritance.observed, SysvBaseOrder.preserves | base_reorder | base_class_position_changed | secondary address points |
| Itanium §2.5 client-owned table | Virtuals.same_lowering, displaced | vfunc_appended, pure_vfunc_added | type_vtable_changed | multiple overriding paths |
| Itanium §2.5 provider-owned table | Virtuals.displaced | vfunc_inserted, vfunc_removed, vfunc_reordered | type_vtable_changed | VTT and adjusting thunks |
| Itanium §5.1 qualified call and virtual call | Virtuals.lost_direct_import | vfunc_signature_changed | removal of old entry or type_vtable_changed | calling through the slot alone |

A getter returns an object built by the DSO. The inheritance probe uses
the old displacement to read an initialized integer. The virtual append
probe reverses ownership. An old derived class has its own method at the
slot the new DSO expects to occupy. Calling that method in place of the
new one demonstrates a slot mismatch without reading past the table.
The retyped probe also binds a qualified call to the original member.
That probe alone cannot establish what an indirect call would decode.
The variant receipts check verdict bounds. Exact diagnostics and
weaker evidence are tested separately for the direct order fragment.

### Virtual signature diagnostics

All 43 operand changes lost the old qualified import. Eleven rebuilt
clients compiled and 32 rejected the replacement. Both compiler and
backend combinations gave BREAKING and TYPE_VTABLE_CHANGED throughout.
The CastXML comparison used to label four class-template replacements
(ullong, handle, memfn, union) as FUNC_VISIBILITY_CHANGED. Both ELF
entries were weak definitions with default visibility. The sole declared
primary signature changed and the old mangled symbol was absent.
[The control](../../tests/test_virtual_instantiation_replacement.py)
keeps the primary signature and hides the definition in a changed DSO.
The corrected checker preserves the visibility diagnosis on this control.

Eight reports still differ in supplementary codes. The Clang run includes
DECLARATION_IDENTITY_RECONCILED_UNRESOLVED in seven class-template
cases and PUBLIC_SURFACE_GREW for the nullptr change under C linkage.
These measurements pair GCC with CastXML and Clang with its own frontend.
Differences between those runs cannot be attributed to one extractor
without also holding the provider fixed.

### Replay at L2

The combined run measured 843 distinct keys in 33 classes, including
basis edits. Rerun the signature class after the visibility fix. When
joining measurements put that file last. The 645 typed probes require
the following findings from **each** backend in addition to verdict
bounds. An unrelated finding of the same severity fails the replay.
The last column counts changes in the set of supplied codes between
the two compiler and backend combinations.

| Typed probes | Rows | Minimum required findings | Different sets |
| --- | ---: | --- | ---: |
| Add, remove or grow a base | 172 | TYPE_FIELD_OFFSET_CHANGED | 34 |
| Change direct to virtual or back | 86 | TYPE_FIELD_OFFSET_CHANGED and BASE_CLASS_VIRTUAL_CHANGED | 36 |
| Swap direct bases | 43 | BASE_CLASS_POSITION_CHANGED and BASE_CLASS_OFFSET_CHANGED | 0 |
| Change virtual slots or signature | 258 | TYPE_VTABLE_CHANGED | 52 |
| Add a specialization | 43 | FUNC_ADDED | 16 |
| Drop a specialization | 43 | INSTANTIATION_MISSING_FROM_BINARY | 1 |

Both producers agreed on old-client and rebuild outcomes in these 645
cases. Of the 139 code-set differences, all 43 pure virtual additions
include TYPE_BECAME_ABSTRACT and TYPE_VTABLE_CHANGED on both paths.
Clang can additionally import a runtime symbol. Agreement on a required
finding is weaker than equality of reports, and a changed import can
reflect a genuine difference in the compiled providers. L2 here is a
tested budget. Only the separate exact studies establish minima.
