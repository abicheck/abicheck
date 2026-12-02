import AbiLean.ModuleReexports

namespace AbiLean.ModulePartitions

abbrev Row := ModuleReexports.Row
abbrev Selection := ModuleReexports.ImportSurface

/-- The partition selected by each of the two sibling-unit lookup probes. -/
def observe (row : Row) : Selection × Selection := ModuleReexports.observe row

def canonical : List Row := ModuleReexports.canonical

theorem reference_size : (BuiltinFloatingLiteral.reference 4).length = 256 :=
  ModuleReexports.reference_size

theorem canonical_size : canonical.length = 16 := ModuleReexports.canonical_size

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe :=
  ModuleReexports.canonical_covers row

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length :=
  ModuleReexports.minimum_rows schedule covered

def partitionNames (selection : Selection) : String × String :=
  (if selection.1 then "facade:api.next" else "facade:api.core",
   if selection.2 then "facade:other.next" else "facade:other.core")

theorem same_observation_same_partition_edges (a b : Row) (h : observe a = observe b) :
    (partitionNames (observe a).1, partitionNames (observe a).2) =
      (partitionNames (observe b).1, partitionNames (observe b).2) :=
  congrArg (fun pair : Selection × Selection => (partitionNames pair.1, partitionNames pair.2)) h

end AbiLean.ModulePartitions
