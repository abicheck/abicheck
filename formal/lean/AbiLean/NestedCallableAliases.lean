import AbiLean.CallableAliasChains

namespace AbiLean.NestedCallableAliases

-- Outer exception state, inner exception state, and named/direct spelling.
abbrev State := CallableAliasChains.State
abbrev Row := State × State

def observe (row : Row) : (Bool × Bool) × (Bool × Bool) :=
  ((row.1.1, row.1.2.1), (row.2.1, row.2.2.1))

def reference : List Row := CallableAliasChains.reference

def representatives : List State :=
  [(false, false, true), (false, true, true), (true, false, true), (true, true, true)]

def canonical : List Row :=
  representatives.flatMap fun old => representatives.map (old, ·)

theorem reference_size : reference.length = 64 := by decide

theorem canonical_size : canonical.length = 16 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  unfold observe
  cases row.1.1 <;> cases row.1.2.1 <;> cases row.2.1 <;> cases row.2.2.1 <;> decide

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

-- For a public alias to a callback field, the same two bits select the
-- nominal argument and its exception specification. The spelling bit
-- chooses a namespace alias or the argument's qualified declaration.
def memberCallbackType (qualified : Bool) (state : Bool × Bool) : String :=
  "int (*Owner::*" ++ (if qualified then "const" else "") ++ ")(" ++
    (if state.1 then "second::Item" else "first::Item") ++ ")" ++
    (if state.2 then " noexcept" else "")

def memberCallbackObservation (qualified : Bool)
    (key : (Bool × Bool) × (Bool × Bool)) : String × String × Option (List String) :=
  let old := memberCallbackType qualified key.1
  let new := memberCallbackType qualified key.2
  (old, new, if old == new then none else some ["TYPEDEF_BASE_CHANGED", old, new])

def observeMemberCallback (qualified : Bool) (row : Row) :=
  memberCallbackObservation qualified (observe row)

theorem member_callback_covers (qualified : Bool) (row : Row) :
    observeMemberCallback qualified row ∈ canonical.map (observeMemberCallback qualified) := by
  obtain ⟨kept, member, equality⟩ := List.mem_map.mp (canonical_covers row)
  exact List.mem_map.mpr ⟨kept, member, congrArg (memberCallbackObservation qualified) equality⟩

theorem member_callback_minimum_rows (qualified : Bool) (schedule : List Row)
    (covered : ∀ row, observeMemberCallback qualified row ∈ schedule.map (observeMemberCallback qualified)) :
    16 ≤ schedule.length := by
  have unique : (canonical.map (observeMemberCallback qualified)).Nodup := by
    cases qualified <;> decide
  have subset : canonical.map (observeMemberCallback qualified) ⊆ schedule.map (observeMemberCallback qualified) := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map (observeMemberCallback qualified))
    (schedule.map (observeMemberCallback qualified)) unique subset

end AbiLean.NestedCallableAliases
