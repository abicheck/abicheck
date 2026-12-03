import AbiLean.TypeTemplateDefaults

namespace AbiLean.ReflectedMemberPointers

abbrev Row := ModuleExports.Row

/-- Each bit chooses one of two distinct types for its factory. The
    alternatives may vary the member's type, the owner or a signature component. -/
abbrev selectedTypes := ModuleExports.observe

/-- The two report slots name different factories and retain both selected types. -/
abbrev returnFindings := TypeTemplateDefaults.report
abbrev findingSchedule := TypeTemplateDefaults.reportSchedule

theorem finding_schedule_covers (row : Row) :
    returnFindings row ∈ findingSchedule.map returnFindings :=
  TypeTemplateDefaults.report_schedule_covers row

theorem canonical_preserves_types_and_findings (row : Row) :
    ∃ representative ∈ ModuleExports.canonical,
      selectedTypes row = selectedTypes representative ∧
      returnFindings row = returnFindings representative :=
  TypeTemplateDefaults.canonical_preserves_findings row

theorem minimum_ordered_types (schedule : List Row)
    (covered : ∀ row, selectedTypes row ∈ schedule.map selectedTypes) :
    ModuleExports.canonical.length = 16 ∧ 16 ≤ schedule.length :=
  TypeTemplateDefaults.minimum_default_pairs schedule covered

theorem minimum_findings (schedule : List Row)
    (covered : ∀ row, returnFindings row ∈ schedule.map returnFindings) :
    findingSchedule.length = 9 ∧ 9 ≤ schedule.length :=
  TypeTemplateDefaults.minimum_report_pairs schedule covered

/-- The isolation contract observes no findings or one changed factory. -/
def isolated (row : Row) : Bool :=
  let (first, second) := returnFindings row
  !(first.isSome && second.isSome)

def isolatedSchedule : List Row := findingSchedule.filter isolated

theorem isolated_schedule_covers (row : Row) (alone : isolated row = true) :
    returnFindings row ∈ isolatedSchedule.map returnFindings := by
  obtain ⟨representative, member, same⟩ := List.mem_map.mp (finding_schedule_covers row)
  have retained : isolated representative = true := by
    simpa [isolated, same] using alone
  exact List.mem_map.mpr ⟨representative, List.mem_filter.mpr ⟨member, retained⟩, same⟩

theorem minimum_isolated_findings (schedule : List Row)
    (covered : ∀ row, isolated row = true →
      returnFindings row ∈ schedule.map returnFindings) :
    isolatedSchedule.length = 5 ∧ 5 ≤ schedule.length := by
  have size : isolatedSchedule.length = 5 := by decide
  have unique : (isolatedSchedule.map returnFindings).Nodup := by decide
  have subset : isolatedSchedule.map returnFindings ⊆ schedule.map returnFindings := by
    intro result member
    obtain ⟨row, retained, rfl⟩ := List.mem_map.mp member
    exact covered row (List.mem_filter.mp retained).2
  refine ⟨size, ?_⟩
  simpa [size] using PackIndexing.required_length
    (isolatedSchedule.map returnFindings) (schedule.map returnFindings) unique subset

theorem combined_findings_schedule_size :
    (findingSchedule.filter fun row => !isolated row).length = 4 := by decide

end AbiLean.ReflectedMemberPointers
