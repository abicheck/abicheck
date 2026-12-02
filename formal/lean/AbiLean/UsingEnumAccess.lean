import AbiLean.PackIndexing

namespace AbiLean.UsingEnumAccess

-- State order: public, protected, private, absent. Client order: external, derived.
abbrev Row := Fin 4 × Fin 4 × Bool

def accepts (state : Fin 4) (derived : Bool) : Bool :=
  state == 0 || (state == 1 && derived)

def observed (row : Row) : Fin 4 × Fin 4 × Bool × Bool :=
  let (old, new, derived) := row
  (old, new, accepts old derived, accepts new derived)

def keep (row : Row) : Bool :=
  let (old, new, derived) := row
  !derived || old == 1 || new == 1

def representative (row : Row) : Row :=
  if keep row then row else (row.1, row.2.1, false)

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨old, new, derived⟩ := row
  cases derived
  · rfl
  · by_cases a : old = 1 <;> by_cases b : new = 1 <;>
      simp [representative, keep, observed, accepts, a, b]

def reference : List Row :=
  (List.finRange 4).flatMap fun old =>
    (List.finRange 4).flatMap fun new => [(old, new, false), (old, new, true)]

def canonical : List Row := reference.filter keep

private theorem state_present (state : Fin 4) : state ∈ List.finRange 4 := by
  have h : state.val < (List.finRange 4).length := by simp
  simpa using List.getElem_mem h

private theorem reference_complete (row : Row) : row ∈ reference := by
  obtain ⟨old, new, derived⟩ := row
  cases derived <;> simp [reference, List.mem_flatMap, state_present]

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  apply List.mem_map_of_mem
  apply List.mem_filter.mpr
  refine ⟨reference_complete _, ?_⟩
  unfold representative
  cases h : keep row
  · simp [keep]
  · simpa only [if_true] using h

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    23 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro pair member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 23 := by decide
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem reference_size : reference.length = 32 := by decide
theorem canonical_size : canonical.length = 23 := by decide

end AbiLean.UsingEnumAccess
