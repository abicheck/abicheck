import AbiLean.ModuleExports

namespace AbiLean.FriendTypeLists

abbrev Access := Bool × Bool

/-- A comparison records loss of access for each previously accepted client. -/
def losses (access : Access × Access) : Access :=
  (access.1.1 && !access.2.1, access.1.2 && !access.2.2)

theorem coverage (row : ModuleExports.Row) :
    ∃ representative ∈ ModuleExports.canonical,
      ModuleExports.observe row = ModuleExports.observe representative ∧
      losses (ModuleExports.observe row) = losses (ModuleExports.observe representative) := by
  obtain ⟨representative, member, same⟩ :=
    List.mem_map.mp (ModuleExports.canonical_covers row)
  exact ⟨representative, member, same.symm, congrArg losses same.symm⟩

theorem minimum_access_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, ModuleExports.observe row ∈ schedule.map ModuleExports.observe) :
    ModuleExports.canonical.length = 16 ∧ 16 ≤ schedule.length :=
  ⟨ModuleExports.canonical_size, ModuleExports.minimum_rows schedule covered⟩

end AbiLean.FriendTypeLists
