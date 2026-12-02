import AbiLean.ModuleExports

namespace AbiLean.TypeTemplateDefaults

/-- The pair records which class template each holder selects. -/
abbrev Defaults := Bool × Bool

/-- A changed default records both the old and new selected templates. -/
def changed (old new : Bool) : Option (Bool × Bool) :=
  if old = new then none else some (old, new)

def findings (pair : Defaults × Defaults) :=
  (changed pair.1.1 pair.2.1, changed pair.1.2 pair.2.2)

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

end AbiLean.TypeTemplateDefaults
