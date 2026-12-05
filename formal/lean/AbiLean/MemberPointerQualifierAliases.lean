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

def parameterType (arrayMember qualified : Bool) : String :=
  let pointer := "api::D::*" ++ (if qualified then "const *" else "*")
  "const element::Record " ++ (if arrayMember then "(" ++ pointer ++ ")[2]" else pointer)

def endpointTypes (arrayMember : Bool) (key : Key) : String × String :=
  (parameterType arrayMember key.1, parameterType arrayMember key.2)

theorem array_and_scalar_types_differ (scalar array : Bool) :
    parameterType false scalar ≠ parameterType true array := by
  cases scalar <;> cases array <;> decide

structure Observation where
  before : String
  after : String
  verdict : String
  findings : List (List String)
  typedClientAccepts : Bool
  directClientAccepts : Bool
  frozenClient : List Nat

def observeKey (arrayMember : Bool) (key : Key) : Observation :=
  let (before, after) := endpointTypes arrayMember key
  if key.1 == key.2 then
    ⟨before, after, "NO_CHANGE", [], true, true, [23]⟩
  else if key.1 then
    ⟨before, after, "API_BREAK",
      [["PARAM_POINTEE_QUALIFIER_CHANGED", "read_slot", before, after]], false, false, [23]⟩
  else
    ⟨before, after, "COMPATIBLE_WITH_RISK",
      [["PARAM_POINTEE_QUALIFIER_ADDED", "read_slot", before, after]], false, true, [23]⟩

def observe (arrayMember : Bool) (row : Scenario) : Observation :=
  observeKey arrayMember (typesKey row)

theorem compaction_preserves_observation (arrayMember : Bool) (row : Scenario) :
    ∃ kept ∈ compact, observe arrayMember kept = observe arrayMember row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem frozen_client_preserved (arrayMember : Bool) (row : Scenario) :
    (observe arrayMember row).frozenClient = [23] := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

theorem typed_client_requires_same_qualification (arrayMember : Bool) (row : Scenario) :
    (observe arrayMember row).typedClientAccepts = (row.1.1 == row.2.1) := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

theorem direct_client_accepts_added_qualification (arrayMember : Bool) (row : Scenario) :
    (observe arrayMember row).directClientAccepts = (!row.1.1 || row.2.1) := by
  obtain ⟨⟨before, _⟩, ⟨after, _⟩⟩ := row
  cases before <;> cases after <;> rfl

private theorem parameter_type_separates (arrayMember a b : Bool)
    (same : parameterType arrayMember a = parameterType arrayMember b) : a = b := by
  cases arrayMember <;> cases a <;> cases b <;> simp_all [parameterType]

theorem minimum_exact_pairs (arrayMember : Bool) (schedule : List Scenario)
    (covers : ∀ row : Scenario, endpointTypes arrayMember (typesKey row) ∈
      schedule.map (endpointTypes arrayMember ∘ typesKey)) :
    4 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 4 := by decide
  have observedKeys : keys ⊆ schedule.map typesKey := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    have equal : typesKey kept = key := Prod.ext
      (parameter_type_separates arrayMember _ _ (congrArg Prod.fst same))
      (parameter_type_separates arrayMember _ _ (congrArg Prod.snd same))
    exact List.mem_map.mpr ⟨kept, included, equal⟩
  simpa [size] using AbiLean.PackIndexing.required_length keys (schedule.map typesKey)
    distinct observedKeys

end AbiLean.MemberPointerQualifierAliases
