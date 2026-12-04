import AbiLean.PackIndexing

namespace AbiLean.CallableAliasChains

-- Terminal type, intermediate syntax, and whether the outer name uses
-- the intermediate alias. The outer syntax and pointer kind are fixed.
abbrev State := Bool × Bool × Bool
abbrev Row := State × State

def observe (row : Row) : Bool × Bool := (row.1.1, row.2.1)

def states : List State :=
  [false, true].flatMap fun terminal =>
    [false, true].flatMap fun intermediateForm =>
      [false, true].map fun indirect => (terminal, intermediateForm, indirect)

def reference : List Row := states.flatMap fun old => states.map (old, ·)

def canonical : List Row :=
  [(false, false, false), (true, false, false)].flatMap fun old =>
    [(false, false, false), (true, false, false)].map (old, ·)

theorem reference_size : reference.length = 64 := by decide

theorem canonical_size : canonical.length = 4 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  unfold observe
  cases row.1.1 <;> cases row.2.1 <;> decide

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 4 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.CallableAliasChains
