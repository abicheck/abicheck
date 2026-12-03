import AbiLean.ModuleExports

namespace AbiLean.TypeTemplateDefaults

/-- The pair records which class template each holder selects. -/
abbrev Defaults := Bool × Bool

/-- A changed default records both the old and new selected templates. -/
def changed (old new : Bool) : Option (Bool × Bool) :=
  if old = new then none else some (old, new)

def findings (pair : Defaults × Defaults) :=
  (changed pair.1.1 pair.2.1, changed pair.1.2 pair.2.2)

def report (row : ModuleExports.Row) := findings (ModuleExports.observe row)

theorem canonical_preserves_findings (row : ModuleExports.Row) :
    ∃ representative ∈ ModuleExports.canonical,
      ModuleExports.observe row = ModuleExports.observe representative ∧
      findings (ModuleExports.observe row) = findings (ModuleExports.observe representative) := by
  obtain ⟨representative, member, equal⟩ :=
    List.mem_map.mp (ModuleExports.canonical_covers row)
  exact ⟨representative, member, equal.symm, congrArg findings equal.symm⟩

/-- The lower bound preserves the selected defaults on both sides, including
    comparisons with no finding that happen to select different stable defaults. -/
theorem minimum_default_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, ModuleExports.observe row ∈ schedule.map ModuleExports.observe) :
    ModuleExports.canonical.length = 16 ∧ 16 ≤ schedule.length :=
  ⟨ModuleExports.canonical_size, ModuleExports.minimum_rows schedule covered⟩

/-- Either stable choice yields no finding, so keep only its first spelling. -/
def reportSchedule : List ModuleExports.Row :=
  ModuleExports.canonical.filter fun row =>
    let (old, new) := ModuleExports.observe row
    !(old.1 && new.1) && !(old.2 && new.2)

theorem report_schedule_covers (row : ModuleExports.Row) :
    report row ∈ reportSchedule.map report := by
  obtain ⟨candidate, member, _, equal⟩ := canonical_preserves_findings row
  change report row = report candidate at equal
  rw [equal]
  have covered : (ModuleExports.canonical.map report).all
      (fun result => decide (result ∈ reportSchedule.map report)) = true := by decide
  have inCanonical : report candidate ∈ ModuleExports.canonical.map report :=
    List.mem_map.mpr ⟨candidate, member, rfl⟩
  exact of_decide_eq_true (List.all_eq_true.mp covered _ inCanonical)

theorem minimum_report_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, report row ∈ schedule.map report) :
    reportSchedule.length = 9 ∧ 9 ≤ schedule.length := by
  have size : reportSchedule.length = 9 := by decide
  have unique : (reportSchedule.map report).Nodup := by decide
  have subset : reportSchedule.map report ⊆ schedule.map report := by
    intro result member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  refine ⟨size, ?_⟩
  simpa [size] using PackIndexing.required_length
    (reportSchedule.map report) (schedule.map report) unique subset

end AbiLean.TypeTemplateDefaults
