import AbiLean.ModuleExports

namespace AbiLean.TemplateArgumentNames

abbrev ReturnTypes := Bool × Bool

/-- For two factories, the report lists whether each selected template changed. -/
def changes (r : ReturnTypes × ReturnTypes) : Bool × Bool :=
  (r.1.1 != r.2.1, r.1.2 != r.2.2)

theorem canonical_preserves_reports (row : ModuleExports.Row) :
    ∃ representative ∈ ModuleExports.canonical,
      ModuleExports.observe row = ModuleExports.observe representative ∧
      changes (ModuleExports.observe row) = changes (ModuleExports.observe representative) := by
  obtain ⟨representative, member, equal⟩ :=
    List.mem_map.mp (ModuleExports.canonical_covers row)
  exact ⟨representative, member, equal.symm, congrArg changes equal.symm⟩

theorem minimum_return_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, ModuleExports.observe row ∈ schedule.map ModuleExports.observe) :
    ModuleExports.canonical.length = 16 ∧ 16 ≤ schedule.length :=
  ⟨ModuleExports.canonical_size, ModuleExports.minimum_rows schedule covered⟩

end AbiLean.TemplateArgumentNames
