import AbiLean.PackIndexing

namespace AbiLean.PackIndexExpression

structure Scenario where
  repeated : Bool
  oldIndex : Bool
  newIndex : Bool
  oldAlternate : Bool
  newAlternate : Bool

def value (repeated index : Bool) : Nat :=
  if repeated then 17 else if index then 11 else 7

def observed (row : Scenario) : Nat × Nat :=
  (value row.repeated row.oldIndex, value row.repeated row.newIndex)

def representative (row : Scenario) : Scenario :=
  if row.repeated then ⟨true, false, false, false, false⟩
  else { row with oldAlternate := false, newAlternate := false }

theorem preserves_values (row : Scenario) :
    observed (representative row) = observed row := by
  cases row with
  | mk repeated old new a b => cases repeated <;> rfl

def canonical : List Scenario :=
  [⟨false, false, false, false, false⟩, ⟨false, false, true, false, false⟩,
   ⟨false, true, false, false, false⟩, ⟨false, true, true, false, false⟩,
   ⟨true, false, false, false, false⟩]

theorem representative_mem (row : Scenario) : representative row ∈ canonical := by
  cases row with
  | mk repeated old new a b =>
    cases repeated <;> cases old <;> cases new <;> simp [representative, canonical]

theorem canonical_covers (row : Scenario) : observed row ∈ canonical.map observed := by
  rw [← preserves_values row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ row : Scenario, observed row ∈ schedule.map observed) :
    5 ≤ schedule.length := by
  have distinct : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro pair member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa [canonical] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) distinct subset

theorem canonical_size : canonical.length = 5 := rfl

end AbiLean.PackIndexExpression
