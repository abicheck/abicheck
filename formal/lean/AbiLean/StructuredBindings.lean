import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.StructuredBindings

abbrev Row := BuiltinFloatingLiteral.Row 4
abbrev Output := Nat × Nat

/-- The two arms select independent elements from the two decompositions. -/
def outputs (selection : Fin 4) : Output :=
  (1 + selection.val / 2, 3 + selection.val % 2)

def observe (row : Row) : Output × Output :=
  (outputs row.1.1, outputs row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 4

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 4 × Fin 4 => (outputs pair.1, outputs pair.2)) same⟩

theorem minimum_output_pairs (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) :
    canonical.length = 16 ∧ 16 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  have size : canonical.length = 16 := BuiltinFloatingLiteral.canonical_sizes.1
  refine ⟨size, ?_⟩
  simpa [size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.StructuredBindings
