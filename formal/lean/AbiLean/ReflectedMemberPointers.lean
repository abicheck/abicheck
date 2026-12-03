import AbiLean.TypeTemplateDefaults

namespace AbiLean.ReflectedMemberPointers

abbrev Row := ModuleExports.Row

/-- The first bit selects the member type or signature and the second selects its owner. -/
abbrev selectedTypes := ModuleExports.observe

/-- The two report slots name different factories and retain both selected types. -/
abbrev returnFindings := TypeTemplateDefaults.report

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
    TypeTemplateDefaults.reportSchedule.length = 9 ∧ 9 ≤ schedule.length :=
  TypeTemplateDefaults.minimum_report_pairs schedule covered

end AbiLean.ReflectedMemberPointers
