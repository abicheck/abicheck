import AbiLean.ModuleExports

namespace AbiLean.SimpleTemplateNames

inductive ReturnType where
  | boxInt
  | boxLong
  deriving DecidableEq

def types (choice : Bool × Bool) : ReturnType × ReturnType :=
  (if choice.1 then .boxLong else .boxInt,
   if choice.2 then .boxLong else .boxInt)

def observe (row : ModuleExports.Row) :
    (ReturnType × ReturnType) × (ReturnType × ReturnType) :=
  let (before, after) := ModuleExports.observe row
  (types before, types after)

theorem coverage (row : ModuleExports.Row) :
    observe row ∈ ModuleExports.canonical.map observe := by
  obtain ⟨representative, member, same⟩ :=
    List.mem_map.mp (ModuleExports.canonical_covers row)
  exact List.mem_map.mpr ⟨representative, member,
    congrArg (fun p : ModuleExports.ImportSurface × ModuleExports.ImportSurface =>
      (types p.1, types p.2)) same⟩

theorem minimum_return_pairs (schedule : List ModuleExports.Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) :
    16 ≤ schedule.length := by
  have unique : (ModuleExports.canonical.map observe).Nodup := by decide
  have subset : ModuleExports.canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [ModuleExports.canonical_size] using PackIndexing.required_length
    (ModuleExports.canonical.map observe) (schedule.map observe) unique subset

end AbiLean.SimpleTemplateNames
