import AbiLean.NestedCallableAliases

namespace AbiLean.CallableSiblingIndirections

-- Sibling type state, callback type state, and named/direct sibling spelling.
-- When the sibling types differ, NestedCallableAliases.minimum_rows applies
-- to the same two observable coordinates.
abbrev Row := NestedCallableAliases.Row

def observeErasedCv (row : Row) : Bool × Bool := (row.1.2.1, row.2.2.1)

def erasedRepresentatives : List NestedCallableAliases.State :=
  [(false, false, true), (false, true, true)]

def erasedCanonical : List Row :=
  erasedRepresentatives.flatMap fun old => erasedRepresentatives.map (old, ·)

theorem erased_canonical_size : erasedCanonical.length = 4 := by decide

theorem erased_canonical_covers (row : Row) :
    observeErasedCv row ∈ erasedCanonical.map observeErasedCv := by
  unfold observeErasedCv
  cases row.1.2.1 <;> cases row.2.2.1 <;> decide

theorem minimum_erased_rows (schedule : List Row)
    (covered : ∀ row, observeErasedCv row ∈ schedule.map observeErasedCv) :
    4 ≤ schedule.length := by
  have unique : (erasedCanonical.map observeErasedCv).Nodup := by decide
  have subset : erasedCanonical.map observeErasedCv ⊆ schedule.map observeErasedCv := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [erased_canonical_size] using PackIndexing.required_length
    (erasedCanonical.map observeErasedCv) (schedule.map observeErasedCv) unique subset

end AbiLean.CallableSiblingIndirections
