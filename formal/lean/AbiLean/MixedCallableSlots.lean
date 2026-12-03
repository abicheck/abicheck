import AbiLean.CallableAliases

namespace AbiLean.MixedCallableSlots

-- Three ordinary types and four callable pointer types. The second field
-- chooses whether the prototype spells that type directly or through an alias.
abbrev State := Fin 7 × Bool
abbrev Row := State × State

def observe (row : Row) : Fin 7 × Fin 7 := (row.1.1, row.2.1)

def reference : List Row :=
  CallableAliases.orderedPairs ((List.finRange 7).flatMap fun t => [(t, false), (t, true)])

def representatives : List State := (List.finRange 7).map (·, true)

def canonical : List Row := CallableAliases.orderedPairs representatives

set_option maxRecDepth 8192 in
theorem reference_size : reference.length = 196 := by decide

theorem canonical_size : canonical.length = 49 := by decide

private theorem named_mem (t : Fin 7) : (t, true) ∈ representatives := by
  have limit : t.val < (List.finRange 7).length := by simp
  have included : t ∈ List.finRange 7 := by simpa using List.getElem_mem limit
  exact List.mem_map.mpr ⟨t, included, rfl⟩

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply List.mem_map.mpr
  refine ⟨((row.1.1, true), (row.2.1, true)), ?_, rfl⟩
  exact List.mem_flatMap.mpr ⟨_, named_mem row.1.1,
    List.mem_map.mpr ⟨_, named_mem row.2.1, rfl⟩⟩

set_option maxRecDepth 8192 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 49 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.MixedCallableSlots
