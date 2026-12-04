import AbiLean.PackIndexArrayReturns

namespace AbiLean.MemberPointerReferenceAliases

/- The element type and the state of the method and array controls reuse the
   two-axis schedule. Three spellings share the same semantic types. -/
open AbiLean.PackIndexArrayReturns

inductive Spelling where
  | parameterAlias | memberPointerAlias | direct
  deriving DecidableEq

abbrev Release := State × Spelling
abbrev Scenario := Release × Release

def layout (row : Scenario) : Key := (row.1.1, row.2.1)

def representative (key : Key) : Scenario :=
  ((key.1, .parameterAlias), (key.2, .parameterAlias))

def spellings (state : State) : List Release :=
  [(state, .parameterAlias), (state, .memberPointerAlias), (state, .direct)]

def reference : List Scenario := keys.flatMap fun (old, new) =>
  (spellings old).flatMap fun before => (spellings new).map (before, ·)

def compact : List Scenario := keys.map representative

theorem reference_size : reference.length = 144 := by
  simp [reference, keys, states, spellings]

theorem compact_size : compact.length = 16 := by decide

theorem reference_covers (row : Scenario) : row ∈ reference := by
  obtain ⟨⟨old, oldSpelling⟩, ⟨new, newSpelling⟩⟩ := row
  cases oldSpelling <;> cases newSpelling <;>
    exact List.mem_flatMap.mpr ⟨(old, new), keys_complete (old, new), by simp [spellings]⟩

def parameters (state : State) : List String :=
  if state.2 then
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (control::D::*const &)(int) const", "int api::D::*&&",
      "int (api::D::*&&)() const && noexcept",
      if state.1 then "long (api::D::*const &)[3]" else "int (api::D::*const &)[3]",
      "int (api::D::*&&)[3][2]", "int (api::D::*const &)[2][3]",
      "int (control::D::*&)[2]"]
  else
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (api::D::*const &)(int) const", "int api::D::*&", "int (api::D::*&&)() const &",
      if state.1 then "long (api::D::*const &)[2]" else "int (api::D::*const &)[2]",
      "int (api::D::*&&)[2][3]", "int (api::D::*const &)[6]", "int (api::D::*&)[2]"]

def names : List String :=
  ["read_field", "invoke_owner", "read_category", "invoke_exception",
    "read_array", "read_matrix", "read_rank", "read_array_owner"]

def projected (key : Key) : List String × List String × List String × Option (List Nat) :=
  let before := parameters key.1
  let after := parameters key.2
  let changed := ((List.zip names (List.zip before after)).filter
    (fun (_, old, new) => old != new)).map Prod.fst
  let client := if before == after then
    some [if key.1.1 then 37 else 23, if key.1.2 then 31 else 23, 23, 23,
      if key.1.2 then 37 else 23, if key.1.2 then 31 else 37, 41,
      if key.1.2 then 31 else 23] else none
  (before, after, changed, client)

def observe (row : Scenario) := projected (layout row)

theorem compaction_preserves_observation (row : Scenario) :
    ∃ kept ∈ compact, observe kept = observe row := by
  exact ⟨representative (layout row),
    List.mem_map_of_mem representative (keys_complete (layout row)), rfl⟩

theorem parameters_separate (a b : State) (same : parameters a = parameters b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [parameters]

theorem projection_separates (a b : Key) (same : projected a = projected b) : a = b := by
  exact Prod.ext (parameters_separate a.1 b.1 (congrArg Prod.fst same))
    (parameters_separate a.2 b.2 (congrArg (fun projection => projection.2.1) same))

theorem minimum_reference_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 16 := by decide
  have observedKeys : keys ⊆ schedule.map layout := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    exact List.mem_map.mpr ⟨kept, included, projection_separates (layout kept) key same⟩
  simpa [size] using PackIndexing.required_length keys (schedule.map layout) distinct observedKeys

end AbiLean.MemberPointerReferenceAliases
