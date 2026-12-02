import AbiLean.PackIndexing

namespace AbiLean.BuiltinFloatingLiteral

/-- A meaning indexes a measured pair of declared type and promoted bits. -/
abbrev State (n : Nat) := Fin n × Fin 4
abbrev Row (n : Nat) := State n × State n

def observe (row : Row n) : Fin n × Fin n :=
  (row.1.1, row.2.1)

def states (n : Nat) : List (State n) := (List.finRange n).flatMap fun meaning =>
  (List.finRange 4).map fun spelling => (meaning, spelling)

def reference (n : Nat) : List (Row n) := (states n).flatMap fun old =>
  (states n).map fun new => (old, new)

def canonical (n : Nat) : List (Row n) := (List.finRange n).flatMap fun old =>
  (List.finRange n).map fun new => ((old, 0), (new, 0))

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem canonical_covers (row : Row n) : observe row ∈ (canonical n).map observe := by
  obtain ⟨⟨old, _⟩, ⟨new, _⟩⟩ := row
  have selected : ((old, 0), (new, 0)) ∈ canonical n :=
    List.mem_flatMap_of_mem (mem_finRange old) (List.mem_map_of_mem _ (mem_finRange new))
  exact List.mem_map.mpr ⟨_, selected, rfl⟩

set_option maxRecDepth 8192 in
theorem reference_sizes : (reference 4).length = 256 ∧ (reference 6).length = 576 :=
  ⟨rfl, rfl⟩

theorem canonical_sizes : (canonical 4).length = 16 ∧ (canonical 6).length = 36 :=
  ⟨rfl, rfl⟩

private theorem minimum_rows (schedule : List (Row n))
    (unique : ((canonical n).map observe).Nodup)
    (covered : ∀ row, observe row ∈ schedule.map observe) :
    (canonical n).length ≤ schedule.length := by
  have subset : (canonical n).map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa using PackIndexing.required_length
    ((canonical n).map observe) (schedule.map observe) unique subset

theorem minimum_ordinary (schedule : List (Row 4))
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length :=
  minimum_rows schedule (by decide) covered

set_option maxRecDepth 8192 in
theorem minimum_with_half (schedule : List (Row 6))
    (covered : ∀ row, observe row ∈ schedule.map observe) : 36 ≤ schedule.length :=
  minimum_rows schedule (by decide) covered

end AbiLean.BuiltinFloatingLiteral
