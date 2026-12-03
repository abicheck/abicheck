import AbiLean.PackIndexing

namespace AbiLean.CallableAliases

abbrev Spelling := Fin 6
abbrev Row := Spelling × Spelling

-- Absent, false, 0, bare, true, 1. One fixed alias form and pointer type
-- with every other component held fixed.
def nonthrowing (s : Spelling) : Bool := s.val >= 3

def observe (r : Row) : Bool × Bool := (nonthrowing r.1, nonthrowing r.2)

def reference : List Row :=
  (List.finRange 6).flatMap fun old => (List.finRange 6).map fun new => (old, new)

def canonical : List Row := [(0, 0), (0, 3), (3, 0), (3, 3)]

theorem reference_size : reference.length = 36 := by decide

theorem canonical_size : canonical.length = 4 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  unfold observe
  cases nonthrowing row.1 <;> cases nonthrowing row.2 <;>
    decide

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 4 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.CallableAliases
