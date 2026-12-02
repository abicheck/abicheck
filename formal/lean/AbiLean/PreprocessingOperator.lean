import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.PreprocessingOperator

abbrev Row := BuiltinFloatingLiteral.Row 6
abbrev ReleaseObservation := Bool × Option Bool × Bool

/-- Activated declaration, complete index membership (if known), and ELF export. -/
def observeRelease (meaning : Fin 6) : ReleaseObservation :=
  let declaration := meaning.val / 2
  let named := declaration == 1
  (declaration != 0, if declaration == 2 then none else some named, meaning.val % 2 == 1)

def observe (row : Row) : ReleaseObservation × ReleaseObservation :=
  (observeRelease row.1.1, observeRelease row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 6

theorem reference_size : (BuiltinFloatingLiteral.reference 6).length = 576 :=
  BuiltinFloatingLiteral.reference_sizes.2

theorem canonical_size : canonical.length = 36 :=
  BuiltinFloatingLiteral.canonical_sizes.2

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 6 × Fin 6 => (observeRelease pair.1, observeRelease pair.2)) same⟩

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

end AbiLean.PreprocessingOperator
