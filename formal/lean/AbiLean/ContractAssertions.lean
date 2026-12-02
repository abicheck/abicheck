import AbiLean.BuiltinFloatingLiteral

namespace AbiLean.ContractAssertions

abbrev Row := BuiltinFloatingLiteral.Row 8
abbrev Outcomes := Bool × Bool × Bool

/-- True means the frozen client's instantiation is rejected. -/
def outcomes (selection : Fin 8) : Outcomes :=
  (selection.val / 4 == 1, selection.val / 2 % 2 == 1, selection.val % 2 == 1)

def observe (row : Row) : Outcomes × Outcomes :=
  (outcomes row.1.1, outcomes row.2.1)

def canonical : List Row := BuiltinFloatingLiteral.canonical 8

def report (row : Row) : Outcomes :=
  let (old, new) := observe row
  (!old.1 && new.1, !old.2.1 && new.2.1, !old.2.2 && new.2.2)

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (BuiltinFloatingLiteral.canonical_covers row)
  exact List.mem_map.mpr ⟨candidate, member,
    congrArg (fun pair : Fin 8 × Fin 8 => (outcomes pair.1, outcomes pair.2)) same⟩

theorem minimum_ordered_pairs (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) :
    canonical.length = 64 ∧ 64 ≤ schedule.length := by
  have size : canonical.length = 64 := by decide
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro outcome member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  refine ⟨size, ?_⟩
  simpa [size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

/-- A fully accepting old release represents every set of newly rejected clients. -/
def reportSchedule : List Row := canonical.filter fun row => row.1.1.val == 0

theorem report_schedule_covers (row : Row) : report row ∈ reportSchedule.map report := by
  obtain ⟨candidate, member, same⟩ := List.mem_map.mp (canonical_covers row)
  have equal : report row = report candidate :=
    congrArg (fun pair : Outcomes × Outcomes =>
      (!pair.1.1 && pair.2.1, !pair.1.2.1 && pair.2.2.1, !pair.1.2.2 && pair.2.2.2)) same.symm
  rw [equal]
  have allCovered : (canonical.map report).all
      (fun result => decide (result ∈ reportSchedule.map report)) = true := by decide
  have inCanonical : report candidate ∈ canonical.map report :=
    List.mem_map.mpr ⟨candidate, member, rfl⟩
  exact of_decide_eq_true (List.all_eq_true.mp allCovered _ inCanonical)

theorem minimum_report_pairs (schedule : List Row)
    (covered : ∀ row, report row ∈ schedule.map report) :
    reportSchedule.length = 8 ∧ 8 ≤ schedule.length := by
  have size : reportSchedule.length = 8 := by decide
  have unique : (reportSchedule.map report).Nodup := by decide
  have subset : reportSchedule.map report ⊆ schedule.map report := by
    intro result member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  refine ⟨size, ?_⟩
  simpa [size] using PackIndexing.required_length
    (reportSchedule.map report) (schedule.map report) unique subset

end AbiLean.ContractAssertions
