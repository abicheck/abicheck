import AbiLean.ApiBasis.Composition
import AbiLean.ApiBasis.Pairs.Edits

/-!
# Where two edits are not the worse of the two

`Composition.independent_edits` gives the outcome of two edits that no use depends
on together. The pairs here have such a use: one edit undoes the other, or two
harmless ones do harm. The kernel computes each statement from the declarations.
The outcomes of the single edits and all other pairs are in
`formal/fixtures/api_pairs.csv`; each statement costs the kernel about 1 GB, so
this file holds one of each kind.
-/
namespace AbiLean.ApiBasis.Pairs

/-- The client is valid: every line compiles against the old header, prints what
it printed, and the old library answers everything the built client holds. -/
theorem old_side_valid :
    baseValues.all Option.isSome = true ∧ outcome base = (.keeps, .accepts) := by
  constructor <;> decide +kernel

def two (m n : String) : Option (OldClient × Rebuilt) :=
  (edits.find? (·.name = m)).bind fun x => (edits.find? (·.name = n)).bind fun y =>
    (together x y).map outcome

/-- A removed record, a source break alone, comes back as an alias of a twin:
nobody notices. -/
theorem alias_repairs_removal :
    two "spare_removed" "typedef_added_for_record" = some (.keeps, .accepts) := by
  decide +kernel

/-- A member put into the bytes a shorter array leaves moves nothing. Each of the
two alone breaks every client built before. -/
theorem member_takes_array_bytes :
    two "middle_inserted" "array_shrunk" = some (.keeps, .accepts) := by
  decide +kernel

/-- Each of two members alone fits in the tail padding and breaks nobody; both do
not fit. -/
theorem padding_holds_one :
    two "cell_tail_filled" "cell_gap_filled" = some (.breaks, .accepts) := by
  decide +kernel

end AbiLean.ApiBasis.Pairs
