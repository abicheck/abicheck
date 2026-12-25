import AbiLean.ApiBasis.Composition
import AbiLean.ApiBasis.Pairs.Edits

/-!
# The client of the pairs is valid

A pair says something only when the client works before both edits. The outcomes
of the pairs, among them those that are not the worse of their two edits, are
computed by `ApiPairsExport.lean` into `formal/fixtures/api_pairs.csv`. They are
not restated as theorems: the kernel needs several GB for one pair.
-/
namespace AbiLean.ApiBasis.Pairs

/-- Every line compiles against the old header and prints what it printed, and the
old library answers everything the built client holds. -/
theorem old_side_valid :
    baseValues.all Option.isSome = true ∧ outcome base = (.keeps, .accepts) := by
  constructor <;> decide +kernel

end AbiLean.ApiBasis.Pairs
