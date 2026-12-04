import AbiLean.MemberPointerReferenceAliases

namespace AbiLean.MemberPointerQualifierAliases

open AbiLean.MemberPointerReferenceAliases (Spelling)

abbrev Release := Bool × Spelling
abbrev Scenario := Release × Release
abbrev Key := Bool × Bool

def states : List Bool := [false, true]
def keys : List Key := states.flatMap fun left => states.map (left, ·)

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨left, right⟩ := key
  cases left <;> cases right <;> decide

def spellingReleases (qualified : Bool) : List Release :=
  [(qualified, .parameterAlias), (qualified, .memberPointerAlias), (qualified, .direct)]

def reference : List Scenario := keys.flatMap fun (left, right) =>
  (spellingReleases left).flatMap fun before => (spellingReleases right).map (before, ·)

def representative (key : Key) : Scenario := ((key.1, .parameterAlias), (key.2, .parameterAlias))
def compact : List Scenario := keys.map representative
def typesKey (row : Scenario) : Key := (row.1.1, row.2.1)

theorem reference_size : reference.length = 36 := by decide
theorem compact_size : compact.length = 4 := by decide
theorem reference_nodup : reference.Nodup := by decide

theorem reference_complete (row : Scenario) : row ∈ reference := by
  obtain ⟨⟨before, beforeSpelling⟩, ⟨after, afterSpelling⟩⟩ := row
  cases before <;> cases after <;> cases beforeSpelling <;> cases afterSpelling <;> decide

def parameterType (qualified : Bool) : String :=
  "const element::Record api::D::*" ++ (if qualified then "const *" else "*")

def endpointTypes (key : Key) : String × String :=
  (parameterType key.1, parameterType key.2)

structure Observation where
  before : String
  after : String
  verdict : String
  findings : List (List String)
  typedClientAccepts : Bool
  directClientAccepts : Bool
  frozenClient : List Nat

def observeKey (key : Key) : Observation :=
  let (before, after) := endpointTypes key
  if key.1 == key.2 then
    ⟨before, after, "NO_CHANGE", [], true, true, [23]⟩
  else if key.1 then
    ⟨before, after, "API_BREAK",
      [["PARAM_POINTEE_QUALIFIER_CHANGED", "read_slot", before, after]], false, false, [23]⟩
  else
    ⟨before, after, "COMPATIBLE_WITH_RISK",
      [["PARAM_POINTEE_QUALIFIER_ADDED", "read_slot", before, after]], false, true, [23]⟩

def observe (row : Scenario) : Observation := observeKey (typesKey row)

theorem compaction_preserves_observation (row : Scenario) :
    ∃ kept ∈ compact, observe kept = observe row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem frozen_client_preserved (row : Scenario) :
    (observe row).frozenClient = [23] := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

theorem typed_client_requires_same_qualification (row : Scenario) :
    (observe row).typedClientAccepts = (row.1.1 == row.2.1) := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

theorem direct_client_accepts_added_qualification (row : Scenario) :
    (observe row).directClientAccepts = (!row.1.1 || row.2.1) := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

private theorem parameter_type_separates (a b : Bool)
    (same : parameterType a = parameterType b) : a = b := by
  cases a <;> cases b <;> simp_all [parameterType]

theorem minimum_exact_pairs (schedule : List Scenario)
    (covers : ∀ row : Scenario, endpointTypes (typesKey row) ∈
      schedule.map (endpointTypes ∘ typesKey)) :
    4 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 4 := by decide
  have observedKeys : keys ⊆ schedule.map typesKey := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    have equal : typesKey kept = key := Prod.ext
      (parameter_type_separates _ _ (congrArg Prod.fst same))
      (parameter_type_separates _ _ (congrArg Prod.snd same))
    exact List.mem_map.mpr ⟨kept, included, equal⟩
  simpa [size] using AbiLean.PackIndexing.required_length keys (schedule.map typesKey)
    distinct observedKeys

end AbiLean.MemberPointerQualifierAliases
