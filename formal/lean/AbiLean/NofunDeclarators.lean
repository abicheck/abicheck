import AbiLean.ModuleExports

namespace AbiLean.NofunDeclarators

inductive ReturnKind where
  | pointer
  | reference
  deriving DecidableEq

def kind (isReference : Bool) : ReturnKind :=
  if isReference then .reference else .pointer

def pointerDepth (isReference : Bool) : Nat := if isReference then 0 else 1

def signature (pair : Bool × Bool) : (ReturnKind × Nat) × (ReturnKind × Nat) :=
  ((kind pair.1, pointerDepth pair.1), (kind pair.2, pointerDepth pair.2))

def observe (row : ModuleExports.Row) :=
  let (old, new) := ModuleExports.observe row
  (signature old, signature new)

theorem canonical_covers (row : ModuleExports.Row) :
    observe row ∈ ModuleExports.canonical.map observe := by
  obtain ⟨representative, member, equal⟩ :=
    List.mem_map.mp (ModuleExports.canonical_covers row)
  exact List.mem_map.mpr ⟨representative, member,
    congrArg (fun pair : ModuleExports.ImportSurface × ModuleExports.ImportSurface =>
      (signature pair.1, signature pair.2)) equal⟩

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

end AbiLean.NofunDeclarators
