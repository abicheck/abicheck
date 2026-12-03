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

/-- The fixture reports an inline-body change when either branch output changes. -/
def branchDelta (row : Row) : Bool :=
  (observe row).1 != (observe row).2

theorem canonical_preserves_branch_delta (row : Row) :
    ∃ candidate ∈ canonical, observe row = observe candidate ∧
      branchDelta row = branchDelta candidate := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (canonical_covers row)
  exact ⟨candidate, member, same.symm,
    congrArg (fun pair : Output × Output => pair.1 != pair.2) same.symm⟩

def reportSchedule : List Row := [((0, 0), (0, 0)), ((0, 0), (1, 0))]

theorem report_schedule_covers (row : Row) :
    branchDelta row ∈ reportSchedule.map branchDelta := by
  have reports : reportSchedule.map branchDelta = [false, true] := by decide
  rw [reports]
  cases branchDelta row <;> simp

theorem minimum_report_pairs (schedule : List Row)
    (covered : ∀ row, branchDelta row ∈ schedule.map branchDelta) :
    reportSchedule.length = 2 ∧ 2 ≤ schedule.length := by
  have unique : (reportSchedule.map branchDelta).Nodup := by decide
  have subset : reportSchedule.map branchDelta ⊆ schedule.map branchDelta := by
    intro report member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  refine ⟨rfl, ?_⟩
  simpa [reportSchedule] using PackIndexing.required_length
    (reportSchedule.map branchDelta) (schedule.map branchDelta) unique subset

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
