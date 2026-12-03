import AbiLean.CallableSpecializationTypes

namespace AbiLean.CallableDeducedTypes

-- Direct spelling, an id-expression, and a call are checked for equality by the compiler.
-- The middle spelling parenthesizes the id-expression in the reference profile.
abbrev DeducedState := Bool × Bool × Fin 3
abbrev DeducedRow := DeducedState × DeducedState

def observeDeduced (row : DeducedRow) : (Bool × Bool) × (Bool × Bool) :=
  ((row.1.1, row.1.2.1), (row.2.1, row.2.2.1))

def referenceStates : List DeducedState :=
  ThreeCallableLevels.bits.flatMap fun operand =>
    ThreeCallableLevels.bits.flatMap fun callback =>
      ([0, 1, 2] : List (Fin 3)).map (operand, callback, ·)

def reference : List DeducedRow :=
  referenceStates.flatMap fun old => referenceStates.map (old, ·)

def withCallSpelling (state : NestedCallableAliases.State) : DeducedState :=
  (state.1, state.2.1, 2)

def canonical : List DeducedRow :=
  NestedCallableAliases.canonical.map fun (old, new) =>
    (withCallSpelling old, withCallSpelling new)

theorem reference_size : reference.length = 144 := by
  simp [reference, referenceStates, ThreeCallableLevels.bits]
theorem canonical_size : canonical.length = 16 := by decide

theorem deduced_covered (row : DeducedRow) :
    observeDeduced row ∈ canonical.map observeDeduced := by
  unfold observeDeduced
  cases row.1.1 <;> cases row.1.2.1 <;> cases row.2.1 <;> cases row.2.2.1 <;> decide

theorem minimum_deduced_rows (schedule : List DeducedRow)
    (covered : ∀ row, observeDeduced row ∈ schedule.map observeDeduced) :
    16 ≤ schedule.length := by
  have unique : (canonical.map observeDeduced).Nodup := by decide
  have subset : canonical.map observeDeduced ⊆ schedule.map observeDeduced := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length _ _ unique subset

-- Reference removal uses the intrinsic as its representative spelling.
def intrinsicCanonical : List DeducedRow :=
  NestedCallableAliases.canonical.map fun (old, new) =>
    ((old.1, old.2.1, 1), (new.1, new.2.1, 1))

theorem intrinsic_canonical_size : intrinsicCanonical.length = 16 := by decide

theorem intrinsic_covered (row : DeducedRow) :
    observeDeduced row ∈ intrinsicCanonical.map observeDeduced := by
  have same : intrinsicCanonical.map observeDeduced = canonical.map observeDeduced := by decide
  rw [same]
  exact deduced_covered row

-- A concrete transform can map both operand states to the same type.
-- In that profile the observable pair contains only the two callback states.
def observeStableResult (row : DeducedRow) : Bool × Bool := (row.1.2.1, row.2.2.1)

def stableIntrinsicCanonical : List DeducedRow :=
  CallableSiblingIndirections.erasedCanonical.map fun (old, new) =>
    ((old.1, old.2.1, 1), (new.1, new.2.1, 1))

theorem stable_intrinsic_size : stableIntrinsicCanonical.length = 4 := by decide

theorem stable_intrinsic_covered (row : DeducedRow) :
    observeStableResult row ∈ stableIntrinsicCanonical.map observeStableResult := by
  unfold observeStableResult
  cases row.1.2.1 <;> cases row.2.2.1 <;> decide

theorem minimum_stable_result_rows (schedule : List DeducedRow)
    (covered : ∀ row, observeStableResult row ∈ schedule.map observeStableResult) :
    4 ≤ schedule.length := by
  have unique : (stableIntrinsicCanonical.map observeStableResult).Nodup := by decide
  have subset : stableIntrinsicCanonical.map observeStableResult ⊆
      schedule.map observeStableResult := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [stable_intrinsic_size] using PackIndexing.required_length _ _ unique subset

abbrev RegcallRow := CallableConventionDepth.Conventions.Row

-- Clang x86-64 Linux identifies the keyword and attribute with the same convention.
-- The finite projection is the same two-state convention projection used for vectorcall.
def observeRegcall (row : RegcallRow) : (Bool × Bool) × (Bool × Bool) :=
  ((row.1.1 != 0, row.1.2.1), (row.2.1 != 0, row.2.2.1))

theorem regcall_covered (row : RegcallRow) :
    observeRegcall row ∈ CallableConventionDepth.Conventions.canonical.map observeRegcall := by
  exact CallableSpecializationTypes.vectorcall_covered row

theorem minimum_regcall_rows (schedule : List RegcallRow)
    (covered : ∀ row, observeRegcall row ∈ schedule.map observeRegcall) :
    16 ≤ schedule.length := by
  exact CallableSpecializationTypes.minimum_vectorcall_rows schedule covered

end AbiLean.CallableDeducedTypes
