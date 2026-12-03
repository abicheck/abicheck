import AbiLean.CallableAliasChains

namespace AbiLean.NestedCallableAliases

-- Outer exception state, inner exception state, and named/direct spelling.
abbrev State := CallableAliasChains.State
abbrev Row := State × State

def observe (row : Row) : (Bool × Bool) × (Bool × Bool) :=
  ((row.1.1, row.1.2.1), (row.2.1, row.2.2.1))

def reference : List Row := CallableAliasChains.reference

def representatives : List State :=
  [(false, false, true), (false, true, true), (true, false, true), (true, true, true)]

def canonical : List Row :=
  representatives.flatMap fun old => representatives.map (old, ·)

theorem reference_size : reference.length = 64 := by decide

theorem canonical_size : canonical.length = 16 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  unfold observe
  cases row.1.1 <;> cases row.1.2.1 <;> cases row.2.1 <;> cases row.2.2.1 <;> decide

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.NestedCallableAliases
