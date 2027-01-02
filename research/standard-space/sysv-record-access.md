# C and C++ record edits

The schedule contains 49 rows for each class below. Six carry an existing
basis edit into other scopes and standards. The 43 operand rows are new.
The denominator remains 22,437. The scheduler previously assigned C to 15
operands in each of the access and destructor classes. C has neither
[class.access] nor [class.dtor]. For these classes, match old to new rows
by class and operand, then recompute standard, spelling, scope and position
under the C++ constraint. The pointee edit still includes C11, C17 and C23.
All previously exported Lean rows are unchanged.

| Rule or combination | Lean result | Native test or measurement | Finding | Old / new evidence | Open |
| --- | --- | --- | --- | --- | --- |
| C++17 [class.access], [class.protected], class or struct defaults | FieldAccess.loss, source_break, preserves, minimum, need_each | test_access_reports, test_incomplete_debug_type_hides_either_access | field_access_changed, field_access_widened | L2 / L2 for uniform header verdict | Prove frontend refinement |
| [basic.lookup], C17 §6.5.1, unchanged pointer target layout | RecordNames.member_preserved, source_only | measure struct/pointee_rename | TYPE_REMOVED and TYPE_ADDED | L2 / L2 tested | Minimum and all finding strings |
| Target rename × weak destructor export, Itanium §5.1.4 | Outside RecordNames assumption | test_target_destructor_export | removed dynamic symbol _ZN7VTargetD1Ev | L0 / L0 | Formalize the export and loader step |
| Itanium §2.4 and §3.1, AMD64 §3.2.3, empty user-provided destructor | RecordTriviality.parameter_iff, shifted_guards, memory_result_keeps, nontrivial_member | measure struct/record_triviality_change | TRIVIALLY_COPYABLE_LOST or calling convention finding on broken probes | L2 / L2 tested | Full transport proof, minima, backend differences |

Lean sources live in [ApiVariants](../../formal/lean/AbiLean/ApiVariants).
The focused tests are in [test_sysv_field_access.py](../../tests/test_sysv_field_access.py).
These source observations do not certify another SysV ABI family.

## Field access

For the public C++17 header, hold the record key fixed between releases.
Each side has four spellings including the omitted access label. Unrelated
users, derived members on their own objects and members of the class have
different access. A lost reader gives API_BREAK. The sole int member keeps
its representation. There are 2 × 4 × 4 configurations. The six ordered
changes have different operands, and all unchanged cases give NO_CHANGE.
The [seven representatives](../../formal/fixtures/field_access.tsv)
retain verdict, ordered codes, symbol, text and old and new operands.
The theorem excludes unrelated report metadata.

The DSO uses a pointer to Ticket. A changed return constant keeps the
comparison of identical access levels a real rebuild. With the GNU build ID
disabled, the stripped images at each fixed version are identical across
labels. Even the entire debug DSO can be shared by different installed
headers when the implementation only forward declares Ticket. Fixing either
side and varying the opposite header then distinguishes API_BREAK from
NO_CHANGE. This proves a worst-case need for declaration evidence on both
sides. Complete DWARF can expose more. In the GCC public-to-private probe
L1/L1 recovered the field change at COMPATIBLE_WITH_RISK, while both mixed
directions gave UNCONFIRMED.

| Compiler | 32 cases | 7 cases with six weaker comparisons |
| --- | ---: | ---: |
| GCC 14.2 | 71.63 s | 28.11 s |
| Clang 19.1.7 | 72.10 s | 27.66 s |

Elapsed times include compilation and CLI comparisons under concurrent load.
The header test used CastXML 0.8. The separate variant measurements used
both CastXML and Clang, binutils 2.44 and glibc 2.41 on Linux x86-64.

## Variant checks

The 147 rows took 278.278 s with four jobs on a fresh run. Each compiler observed 98 old clients that kept working but failed to
recompile, 15 that broke and rebuilt successfully, and 34 that worked
both ways. Two different effects appeared during measurement.

* GCC emitted weak complete and base destructor definitions for a static
  non-trivial target. A generated relocation against the complete destructor
  loads before the rename and fails after it. The isolated source edit hides
  the target on both sides for this operand. The exported case stays in CI
  on compilers that emit the symbol.
* A stack argument becoming an invisible reference can accidentally see
  a usable address. The two subsequent integer arguments now have distinct
  values, 17 and 29. A one-register shift violates at least one check.

The variant receipts check verdict bounds for the selected client and other
modeled uses. In four cases (vector, ref, ref_const, rref) CastXML and Clang
differ on triviality risk for other clients. Report equality across those
frontends remains open. The access matrix has a stronger exact report test.

```sh
(cd formal/lean && lake build)
(cd formal/lean && lake env lean --run FieldAccessExport.lean) | diff - formal/fixtures/field_access.tsv
python -m pytest -qs tests/test_sysv_field_access.py
python -m abiforge.run.api_variants measure "$(mktemp -d)/rows.jsonl" --only struct/member_access_change struct/pointee_rename struct/record_triviality_change --jobs 4
```
