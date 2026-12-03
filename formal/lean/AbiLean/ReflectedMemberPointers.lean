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

end AbiLean.ReflectedMemberPointers
