import AbiLean.PackIndexing

namespace AbiLean.AsmDeclaration

abbrev Count := Fin 2
abbrev Spelling := Fin 3
abbrev State := Count × Spelling
abbrev Row := State × State
abbrev Observation := Nat × Nat

/-- The selected machine observation is the number of emitted no-ops per side. -/
def observe (row : Row) : Observation :=
  (row.1.1.val + 1, row.2.1.val + 1)

def states : List State := (List.finRange 2).flatMap fun count =>
  (List.finRange 3).map fun spelling => (count, spelling)

def reference : List Row := states.flatMap fun old =>
  states.map fun new => (old, new)

def canonical : List Row := (List.finRange 2).flatMap fun old =>
  (List.finRange 2).map fun new => ((old, 0), (new, 0))

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem reference_complete (row : Row) : row ∈ reference := by
  have mem_states (state : State) : state ∈ states :=
    List.mem_flatMap_of_mem (mem_finRange state.1)
      (List.mem_map_of_mem _ (mem_finRange state.2))
  exact List.mem_flatMap_of_mem (mem_states row.1) (List.mem_map_of_mem _ (mem_states row.2))

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨⟨old, _⟩, ⟨new, _⟩⟩ := row
  have selected : ((old, 0), (new, 0)) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) (List.mem_map_of_mem _ (mem_finRange new))
  exact List.mem_map.mpr ⟨_, selected, rfl⟩

theorem reference_size : reference.length = 36 := rfl
theorem canonical_size : canonical.length = 4 := rfl

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 4 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.AsmDeclaration
