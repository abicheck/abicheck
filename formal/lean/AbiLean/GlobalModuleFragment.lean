import AbiLean.ModuleExports

namespace AbiLean.GlobalModuleFragment

abbrev Row := ModuleExports.Row

/-- Each compiler observes whether its importer compiled and whether the binary client returned 5. -/
def joint (row : Row) : (Bool × Bool) × (Bool × Bool) := ModuleExports.observe row

def visible (row : Row) : Bool × Bool := ((joint row).1.1, (joint row).2.1)

def jointSchedule : List Row := ModuleExports.canonical

def visibilitySchedule : List Row :=
  [((0, 0), (0, 0)), ((0, 0), (2, 0)), ((2, 0), (0, 0)), ((2, 0), (2, 0))]

theorem reference_size : (BuiltinFloatingLiteral.reference 4).length = 256 :=
  ModuleExports.reference_size

theorem joint_size : jointSchedule.length = 16 := ModuleExports.canonical_size

theorem joint_covers (row : Row) : joint row ∈ jointSchedule.map joint :=
  ModuleExports.canonical_covers row

theorem joint_minimum (schedule : List Row)
    (covers : ∀ row, joint row ∈ schedule.map joint) : 16 ≤ schedule.length :=
  ModuleExports.minimum_rows schedule covers

theorem visibility_size : visibilitySchedule.length = 4 := rfl

theorem visibility_covers (row : Row) : visible row ∈ visibilitySchedule.map visible := by
  generalize visible row = key
  obtain ⟨before, after⟩ := key
  cases before <;> cases after <;> decide

theorem visibility_minimum (schedule : List Row)
    (covers : ∀ row, visible row ∈ schedule.map visible) : 4 ≤ schedule.length := by
  have unique : (visibilitySchedule.map visible).Nodup := by decide
  have subset : visibilitySchedule.map visible ⊆ schedule.map visible := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covers row
  simpa [visibility_size] using PackIndexing.required_length
    (visibilitySchedule.map visible) (schedule.map visible) unique subset

def visibilityEdit (observation : Bool × Bool) : Option Bool :=
  if observation.1 == observation.2 then none else some observation.2

theorem same_visibility_same_edit (a b : Row) (h : visible a = visible b) :
    visibilityEdit (visible a) = visibilityEdit (visible b) := congrArg visibilityEdit h

end AbiLean.GlobalModuleFragment
