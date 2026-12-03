import AbiLean.ModuleExports

namespace AbiLean.ClassPropertySequences

/-- N5050 [class.pre] lists only `final` and forbids repeated properties. -/
inductive Property where
  | final
  deriving DecidableEq

/-- Include the empty case for a class head without a property sequence. -/
theorem valid_sequences (properties : List Property) :
    properties.Nodup ↔ properties = [] ∨ properties = [.final] := by
  cases properties with
  | nil => simp
  | cons first rest =>
    cases first
    cases rest with
    | nil => simp
    | cons second more =>
      cases second
      simp [List.nodup_cons]

def finality (properties : List Property) : Bool := !properties.isEmpty

theorem finality_preserves_valid_properties (a b : List Property)
    (validA : a.Nodup) (validB : b.Nodup) (same : finality a = finality b) :
    a = b := by
  rcases (valid_sequences a).mp validA with rfl | rfl <;>
    rcases (valid_sequences b).mp validB with rfl | rfl <;>
    simp_all [finality]

/-- Each position records finality for one designated class. Spelling is
    excluded from the observation. The checker depends on the ordered old
    and new finality values. -/
abbrev observe := ModuleExports.observe

theorem canonical_covers (row : ModuleExports.Row) :
    observe row ∈ ModuleExports.canonical.map observe :=
  ModuleExports.canonical_covers row

theorem minimum_finality_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) :
    ModuleExports.canonical.length = 16 ∧ 16 ≤ schedule.length :=
  ⟨ModuleExports.canonical_size, ModuleExports.minimum_rows schedule covered⟩

end AbiLean.ClassPropertySequences
