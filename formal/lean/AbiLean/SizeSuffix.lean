import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.SizeSuffix

abbrev Row := BuiltinFloatingLiteral.Row 4
abbrev Observation := Bool × Nat

/-- Unsignedness and the integer value, independent of radix or suffix spelling. -/
def literal (meaning : Fin 4) : Observation :=
  (meaning.val / 2 == 1, 17 + meaning.val % 2)

def observe (row : Row) : Observation × Observation := (literal row.1.1, literal row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 4

theorem reference_size : (BuiltinFloatingLiteral.reference 4).length = 256 :=
  BuiltinFloatingLiteral.reference_sizes.1

theorem canonical_size : canonical.length = 16 :=
  BuiltinFloatingLiteral.canonical_sizes.1

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 4 × Fin 4 => (literal pair.1, literal pair.2)) same⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.SizeSuffix
