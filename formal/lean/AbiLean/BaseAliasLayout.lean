import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.BaseAliasLayout

open AbiLean.MemberMethodPointerQualifierAliases (State Key states keys keys_complete)

inductive Spelling where
  | alias
  | direct
  | cvAlias
  deriving DecidableEq

abbrev Release := State × Spelling
abbrev Scenario := Release × Release

def projection (row : Scenario) : Key := (row.1.1, row.2.1)

def representative (key : Key) : Scenario := ((key.1, .alias), (key.2, .alias))

def compact : List Scenario := keys.map representative

def releases : List Release :=
  states.flatMap fun state => [.alias, .direct, .cvAlias].map (state, ·)

def reference : List Scenario := releases.flatMap fun before => releases.map (before, ·)

def observeKey (key : Key) : List String × List Nat :=
  if key.1.1 != key.2.1 then (["TYPE_BASE_CHANGED"], [])
  else if key.1.2 != key.2.2 then (["BASE_CLASS_VIRTUAL_CHANGED", "TYPE_BASE_CHANGED"], [])
  else ([], [if key.1.1 then 30 else 18])

def observe (row : Scenario) : Key × (List String × List Nat) :=
  (projection row, observeKey (projection row))

theorem compaction_preserves_observation (row : Scenario) :
    ∃ kept ∈ compact, observe kept = observe row :=
  ⟨representative (projection row),
    List.mem_map_of_mem representative (keys_complete (projection row)), rfl⟩

theorem compact_size : compact.length = 16 := by decide

set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 144 := by decide

theorem compact_is_minimal (schedule : List Scenario)
    (covers : ∀ row : Scenario, observe row ∈ schedule.map observe) :
    compact.length ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have observedKeys : keys ⊆ schedule.map projection := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    exact List.mem_map.mpr ⟨kept, included, congrArg Prod.fst same⟩
  simpa [compact] using AbiLean.PackIndexing.required_length keys (schedule.map projection)
    distinct observedKeys

end AbiLean.BaseAliasLayout
