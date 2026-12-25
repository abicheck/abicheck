import AbiLean.ApiBasis.Composition
import AbiLean.ApiBasis.Pairs.Edits

/-!
# Where two edits are not the worse of the two

`Composition.independent_edits` gives the outcome of two edits that no use depends
on together. The pairs here have such a use: one edit undoes the other, or two
harmless ones do harm. Each statement is computed by the kernel from the
declarations; the whole table is `formal/fixtures/api_pairs.csv`.
-/
namespace AbiLean.ApiBasis.Pairs

/-- The client is valid: every line compiles against the old header, and the old
library answers everything the built client holds. -/
theorem old_side_valid :
    baseValues.all Option.isSome = true ∧
      (imports base.compiled).all (fun k => (base.provides k).isSome) = true ∧
      outcome base = (.keeps, .accepts) := by
  refine ⟨by decide +kernel, by decide +kernel, by decide +kernel⟩

def one (n : String) : Option (OldClient × Rebuilt) :=
  ((edits.find? (·.name = n)).bind Edit.alone).map outcome

def two (m n : String) : Option (OldClient × Rebuilt) :=
  (edits.find? (·.name = m)).bind fun x => (edits.find? (·.name = n)).bind fun y =>
    (together x y).map outcome

/-- A removed record comes back as an alias of a twin: nobody notices. -/
theorem alias_repairs_removal :
    one "spare_removed" = some (.keeps, .rejects) ∧
      two "spare_removed" "typedef_added_for_record" = some (.keeps, .accepts) := by
  constructor <;> decide +kernel

/-- A macro of the old name repairs the source after a rename, and not the
program that was built before it: the symbol is still gone. -/
theorem macro_repairs_source_only :
    one "function_renamed" = some (.breaks, .rejects) ∧
      two "function_renamed" "macro_added_for_function" = some (.breaks, .accepts) := by
  constructor <;> decide +kernel

/-- For a member there is no symbol, so the macro repairs both. -/
theorem macro_repairs_member :
    two "member_renamed" "macro_added_for_member" = some (.keeps, .accepts) := by
  decide +kernel

/-- A member put into the bytes a shorter array leaves moves nothing. -/
theorem member_takes_array_bytes :
    one "array_shrunk" = some (.breaks, .accepts) ∧
      one "middle_inserted" = some (.breaks, .accepts) ∧
      two "middle_inserted" "array_shrunk" = some (.keeps, .accepts) := by
  refine ⟨?_, ?_, ?_⟩ <;> decide +kernel

/-- An overload catches the calls of a removed one: they compile, and give
another result. -/
theorem overload_catches_calls :
    one "get_overload_removed" = some (.breaks, .rejects) ∧
      two "get_overload_added_catching_text" "get_overload_removed" =
        some (.breaks, .differs) := by
  constructor <;> decide +kernel

/-- Each of two members fits in the tail padding, both do not. -/
theorem padding_holds_one :
    one "cell_tail_filled" = some (.keeps, .accepts) ∧
      one "cell_gap_filled" = some (.keeps, .accepts) ∧
      two "cell_tail_filled" "cell_gap_filled" = some (.breaks, .accepts) := by
  refine ⟨?_, ?_, ?_⟩ <;> decide +kernel

end AbiLean.ApiBasis.Pairs
