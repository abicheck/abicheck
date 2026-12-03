import AbiLean.CallableConventionDepth
import AbiLean.CallableSiblingIndirections

namespace AbiLean.CallableSpecializationTypes

abbrev DefaultRow := CallableSiblingIndirections.Row

-- The compiler replays check the canonical specialization for both spellings.
def effectiveArgument (explicitDefault : Bool) : Nat :=
  ((if explicitDefault then some 2 else none) : Option Nat).getD 2

theorem default_argument_equal (explicitDefault : Bool) : effectiveArgument explicitDefault = 2 := by
  cases explicitDefault <;> rfl

def observeDefault (row : DefaultRow) : (Nat × Bool) × (Nat × Bool) :=
  ((effectiveArgument row.1.1, row.1.2.1), (effectiveArgument row.2.1, row.2.2.1))

theorem minimum_default_argument_rows (schedule : List DefaultRow)
    (covered : ∀ row, observeDefault row ∈ schedule.map observeDefault) :
    4 ≤ schedule.length := by
  apply CallableSiblingIndirections.minimum_erased_rows
  intro row
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp (covered row)
  exact List.mem_map.mpr ⟨sample, member, congrArg (fun item => (item.1.2, item.2.2)) equal⟩

theorem default_arguments_covered (row : DefaultRow) :
    observeDefault row ∈ CallableSiblingIndirections.erasedCanonical.map observeDefault := by
  obtain ⟨sample, member, equal⟩ := List.mem_map.mp
    (CallableSiblingIndirections.erased_canonical_covers row)
  apply List.mem_map.mpr
  refine ⟨sample, member, ?_⟩
  let attach (item : Bool × Bool) : (Nat × Bool) × (Nat × Bool) := ((2, item.1), (2, item.2))
  simpa [attach, observeDefault, default_argument_equal, CallableSiblingIndirections.observeErasedCv] using
    congrArg attach equal

abbrev VectorcallRow := CallableConventionDepth.Conventions.Row

-- The three spellings are default, __vectorcall, and the GNU attribute.
-- The last two are the same convention on the tested Clang target.
def observeVectorcall (row : VectorcallRow) : (Bool × Bool) × (Bool × Bool) :=
  ((row.1.1 != 0, row.1.2.1), (row.2.1 != 0, row.2.2.1))

theorem vectorcall_covered (row : VectorcallRow) :
    observeVectorcall row ∈ CallableConventionDepth.Conventions.canonical.map observeVectorcall := by
  rcases row with ⟨⟨oldConvention, oldPrototype, oldSpelling⟩,
                    ⟨newConvention, newPrototype, newSpelling⟩⟩
  change ((oldConvention != 0, oldPrototype), (newConvention != 0, newPrototype)) ∈ _
  cases oldConvention != 0 <;> cases oldPrototype <;>
    cases newConvention != 0 <;> cases newPrototype <;> decide

theorem minimum_vectorcall_rows (schedule : List VectorcallRow)
    (covered : ∀ row, observeVectorcall row ∈ schedule.map observeVectorcall) :
    16 ≤ schedule.length := by
  have unique : (CallableConventionDepth.Conventions.canonical.map observeVectorcall).Nodup := by decide
  have subset : CallableConventionDepth.Conventions.canonical.map observeVectorcall ⊆
      schedule.map observeVectorcall := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [CallableConventionDepth.Conventions.canonical_size] using
    PackIndexing.required_length _ _ unique subset

end AbiLean.CallableSpecializationTypes
