import AbiLean.CallableSiblingIndirections

namespace AbiLean.CallableArrayParameters

abbrev Row := NestedCallableAliases.Row

inductive Binding
  | reference
  | decay

-- The first bit identifies one of two extents in the compiler replay.
def bound (binding : Binding) (extent : Bool) : Option Bool :=
  match binding with
  | .reference => some extent
  | .decay => none

def observe (binding : Binding) (row : Row) : (Option Bool × Bool) × (Option Bool × Bool) :=
  ((bound binding row.1.1, row.1.2.1), (bound binding row.2.1, row.2.2.1))

theorem minimum_reference_rows (schedule : List Row)
    (covered : ∀ row, observe .reference row ∈ schedule.map (observe .reference)) :
    16 ≤ schedule.length := by
  apply NestedCallableAliases.minimum_rows
  intro row
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (covered row)
  apply List.mem_map.mpr
  refine ⟨sample, member, ?_⟩
  let project (item : (Option Bool × Bool) × (Option Bool × Bool)) :=
    ((item.1.1.getD false, item.1.2), (item.2.1.getD false, item.2.2))
  exact congrArg project equal

theorem minimum_decayed_rows (schedule : List Row)
    (covered : ∀ row, observe .decay row ∈ schedule.map (observe .decay)) :
    4 ≤ schedule.length := by
  apply CallableSiblingIndirections.minimum_erased_rows
  intro row
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (covered row)
  exact List.mem_map.mpr ⟨sample, member, congrArg (fun item => (item.1.2, item.2.2)) equal⟩

theorem reference_covers (row : Row) :
    observe .reference row ∈ NestedCallableAliases.canonical.map (observe .reference) := by
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (NestedCallableAliases.canonical_covers row)
  exact List.mem_map.mpr ⟨sample, member, congrArg
    (fun item => ((some item.1.1, item.1.2), (some item.2.1, item.2.2))) equal⟩

theorem decayed_covers (row : Row) :
    observe .decay row ∈ CallableSiblingIndirections.erasedCanonical.map (observe .decay) := by
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp
    (CallableSiblingIndirections.erased_canonical_covers row)
  exact List.mem_map.mpr ⟨sample, member, congrArg
    (fun item => ((none, item.1), (none, item.2))) equal⟩

end AbiLean.CallableArrayParameters
