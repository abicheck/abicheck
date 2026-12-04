import AbiLean.PackIndexing

namespace AbiLean.CallableAliases

abbrev Spelling := Fin 6
abbrev Row := Spelling × Spelling

-- Absent, false, 0, bare, true, 1. One fixed alias form and pointer type
-- with every other component held fixed.
def nonthrowing (s : Spelling) : Bool := s.val >= 3

def observe (r : Row) : Bool × Bool := (nonthrowing r.1, nonthrowing r.2)

def reference : List Row :=
  (List.finRange 6).flatMap fun old => (List.finRange 6).map fun new => (old, new)

def canonical : List Row := [(0, 0), (0, 3), (3, 0), (3, 3)]

theorem reference_size : reference.length = 36 := by decide

theorem canonical_size : canonical.length = 4 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  unfold observe
  cases nonthrowing row.1 <;> cases nonthrowing row.2 <;>
    decide

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 4 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.CallableAliases

namespace AbiLean.CallableAliases

abbrev MemberState := Fin 3 × Spelling
abbrev MemberRow := MemberState × MemberState

-- Each truth state uses the same three forms: literal, named constant,
-- and a compound constant expression. The named form exercises evaluation.
def evaluatedCanonical : List Row := [(1, 1), (1, 4), (4, 1), (4, 4)]

theorem evaluated_canonical_size : evaluatedCanonical.length = 4 := by decide

theorem evaluated_canonical_covers (row : Row) :
    observe row ∈ evaluatedCanonical.map observe := by
  unfold observe
  cases nonthrowing row.1 <;> cases nonthrowing row.2 <;> decide

def observeMemberState (state : MemberState) : Fin 3 × Bool :=
  (state.1, nonthrowing state.2)

def observeMember (row : MemberRow) : (Fin 3 × Bool) × (Fin 3 × Bool) :=
  (observeMemberState row.1, observeMemberState row.2)

def orderedPairs {α : Type} (states : List α) : List (α × α) :=
  states.flatMap fun old => states.map fun new => (old, new)

def memberReference : List MemberRow :=
  orderedPairs ((List.finRange 3).flatMap fun ref => (List.finRange 6).map (ref, ·))

def memberStates : List MemberState :=
  (List.finRange 3).flatMap fun ref => [(ref, 0), (ref, 3)]

def memberCanonical : List MemberRow := orderedPairs memberStates

set_option maxRecDepth 8192 in
theorem member_reference_size : memberReference.length = 324 := by decide

theorem member_canonical_size : memberCanonical.length = 36 := by decide

private def representative (state : MemberState) : MemberState :=
  (state.1, if nonthrowing state.2 then 3 else 0)

private theorem representative_in_states (state : MemberState) :
    representative state ∈ memberStates := by
  have limit : state.1.val < (List.finRange 3).length := by simp
  have included : state.1 ∈ List.finRange 3 := by
    simpa using List.getElem_mem limit
  apply List.mem_flatMap.mpr
  refine ⟨state.1, included, ?_⟩
  cases h : nonthrowing state.2 <;> simp [representative, h]

private theorem preserves_member_state (state : MemberState) :
    observeMemberState (representative state) = observeMemberState state := by
  change (state.1, nonthrowing (if nonthrowing state.2 then 3 else 0)) =
    (state.1, nonthrowing state.2)
  cases nonthrowing state.2 <;> rfl

theorem member_canonical_covers (row : MemberRow) :
    observeMember row ∈ memberCanonical.map observeMember := by
  apply List.mem_map.mpr
  refine ⟨(representative row.1, representative row.2), ?_, ?_⟩
  · exact List.mem_flatMap.mpr ⟨_, representative_in_states row.1,
      List.mem_map.mpr ⟨_, representative_in_states row.2, rfl⟩⟩
  · simp [observeMember, preserves_member_state]

theorem minimum_member_rows (schedule : List MemberRow)
    (covered : ∀ row, observeMember row ∈ schedule.map observeMember) :
    36 ≤ schedule.length := by
  have unique : (memberCanonical.map observeMember).Nodup := by decide
  have subset : memberCanonical.map observeMember ⊆ schedule.map observeMember := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [member_canonical_size] using PackIndexing.required_length
    (memberCanonical.map observeMember) (schedule.map observeMember) unique subset

/-- Before C++17 only the receiver ref qualifier is part of this observation. -/
def refOnly : List (Fin 3 × Fin 3) := orderedPairs (List.finRange 3)

theorem ref_only_size : refOnly.length = 9 := by decide

theorem ref_only_covers (row : Fin 3 × Fin 3) : row ∈ refOnly := by
  have oldLimit : row.1.val < (List.finRange 3).length := by simp
  have newLimit : row.2.val < (List.finRange 3).length := by simp
  have oldMem : row.1 ∈ List.finRange 3 := by simpa using List.getElem_mem oldLimit
  have newMem : row.2 ∈ List.finRange 3 := by simpa using List.getElem_mem newLimit
  exact List.mem_flatMap.mpr ⟨_, oldMem, List.mem_map.mpr ⟨_, newMem, rfl⟩⟩

theorem minimum_ref_only_rows (schedule : List (Fin 3 × Fin 3))
    (covered : ∀ row, row ∈ schedule) : 9 ≤ schedule.length := by
  have unique : refOnly.Nodup := by decide
  simpa [ref_only_size] using PackIndexing.required_length
    refOnly schedule unique (fun key _ => covered key)

end AbiLean.CallableAliases
