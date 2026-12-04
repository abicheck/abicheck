import AbiLean.CallableSiblingIndirections

namespace AbiLean.CallableParameterAdjustment

abbrev Row := NestedCallableAliases.Row

inductive Profile
  | function
  | dataMember

inductive WrittenSlot
  | function
  | functionPointer
  | dataMemberPointer
  | constDataMemberPointer

inductive AdjustedSlot
  | functionPointer
  | dataMemberPointer

def writtenSlot (profile : Profile) (variant : Bool) : WrittenSlot :=
  match profile, variant with
  | .function, false => .function
  | .function, true => .functionPointer
  | .dataMember, false => .dataMemberPointer
  | .dataMember, true => .constDataMemberPointer

def adjust (slot : WrittenSlot) : AdjustedSlot :=
  match slot with
  | .function => .functionPointer
  | .functionPointer => .functionPointer
  | .dataMemberPointer => .dataMemberPointer
  | .constDataMemberPointer => .dataMemberPointer

theorem adjusted_shape (profile : Profile) (variant : Bool) :
    adjust (writtenSlot profile variant) = adjust (writtenSlot profile false) := by
  cases profile <;> cases variant <;> rfl

-- The second bit still distinguishes the two callback types tested by the compiler.
def observe (profile : Profile) (row : Row) : (AdjustedSlot × Bool) × (AdjustedSlot × Bool) :=
  ((adjust (writtenSlot profile row.1.1), row.1.2.1),
   (adjust (writtenSlot profile row.2.1), row.2.2.1))

theorem minimum_adjusted_rows (profile : Profile) (schedule : List Row)
    (covered : ∀ row, observe profile row ∈ schedule.map (observe profile)) :
    4 ≤ schedule.length := by
  apply CallableSiblingIndirections.minimum_erased_rows
  intro row
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (covered row)
  exact List.mem_map.mpr ⟨sample, member, congrArg (fun item => (item.1.2, item.2.2)) equal⟩

theorem adjusted_covers (profile : Profile) (row : Row) :
    observe profile row ∈ CallableSiblingIndirections.erasedCanonical.map (observe profile) := by
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp
    (CallableSiblingIndirections.erased_canonical_covers row)
  apply List.mem_map.mpr
  refine ⟨sample, member, ?_⟩
  let shape := adjust (writtenSlot profile false)
  simpa [observe, adjusted_shape, CallableSiblingIndirections.observeErasedCv, shape] using
    congrArg (fun item => ((shape, item.1), (shape, item.2))) equal

end AbiLean.CallableParameterAdjustment
