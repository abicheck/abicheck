import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.ModuleNames

abbrev Row := BuiltinFloatingLiteral.Row 8
abbrev Observation := Nat × Bool

/-- Named import surface and whether its frozen client needs its initializer. -/
def release (meaning : Fin 8) : Observation :=
  (meaning.val / 2, meaning.val % 2 == 1)

def observe (row : Row) : Observation × Observation := (release row.1.1, release row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 8

set_option maxRecDepth 8192 in
theorem reference_size : (BuiltinFloatingLiteral.reference 8).length = 1024 := rfl

theorem canonical_size : canonical.length = 64 := rfl

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 8 × Fin 8 => (release pair.1, release pair.2)) same⟩

set_option maxRecDepth 8192 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 64 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.ModuleNames
