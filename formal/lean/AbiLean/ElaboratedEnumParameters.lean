import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.ElaboratedEnumParameters

abbrev Row := BuiltinFloatingLiteral.Row 6
abbrev Slot := Nat × Nat

/-- The enum selected by lookup and its by-value, pointer or reference form. -/
def slot (meaning : Fin 6) : Slot := (meaning.val / 3, meaning.val % 3)

def observe (row : Row) : Slot × Slot := (slot row.1.1, slot row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 6

theorem reference_size : (BuiltinFloatingLiteral.reference 6).length = 576 :=
  BuiltinFloatingLiteral.reference_sizes.2

theorem canonical_size : canonical.length = 36 :=
  BuiltinFloatingLiteral.canonical_sizes.2

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 6 × Fin 6 => (slot pair.1, slot pair.2)) same⟩

set_option maxRecDepth 8192 in
theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 36 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.ElaboratedEnumParameters
