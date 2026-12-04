import AbiLean.PackIndexArrayReturns

namespace AbiLean.MemberPointerReferenceAliases

/- The same two independent edits and one spelling bit as the existing schedule.
   Here the semantic bits select a data member type and the method controls. -/
open AbiLean.PackIndexArrayReturns

def parameters (state : State) : List String :=
  if state.2 then
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (control::D::*const &)() const", "int api::D::*&&",
      "int (api::D::*&&)() const noexcept"]
  else
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (api::D::*const &)() const", "int api::D::*&", "int (api::D::*&&)() const"]

def names : List String := ["read_field", "invoke_owner", "read_category", "invoke_exception"]

def projected (key : Key) : List String × List String × List String × Option (List Nat) :=
  let before := parameters key.1
  let after := parameters key.2
  let changed := ((List.zip names (List.zip before after)).filter
    (fun (_, old, new) => old != new)).map Prod.fst
  let client := if before == after then
    some [if key.1.1 then 37 else 23, if key.1.2 then 31 else 23, 23, 23] else none
  (before, after, changed, client)

def observe (row : Scenario) := projected (observed row)

theorem compaction_preserves_observation (row : Scenario) :
    ∃ kept ∈ compact, observe kept = observe row := by
  obtain ⟨kept, included, same, _, _⟩ := compact_preserves row
  exact ⟨kept, included, congrArg projected same⟩

theorem parameters_separate (a b : State) (same : parameters a = parameters b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [parameters]

theorem projection_separates (a b : Key) (same : projected a = projected b) : a = b := by
  exact Prod.ext (parameters_separate a.1 b.1 (congrArg Prod.fst same))
    (parameters_separate a.2 b.2 (congrArg (fun projection => projection.2.1) same))

theorem minimum_reference_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  apply minimum_rows schedule
  intro key
  obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (canonical key))
  exact List.mem_map.mpr ⟨kept, included, projection_separates (observed kept) key same⟩

end AbiLean.MemberPointerReferenceAliases
