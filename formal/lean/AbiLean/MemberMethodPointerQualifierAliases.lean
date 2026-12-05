import AbiLean.MemberPointerQualifierAliases

namespace AbiLean.MemberMethodPointerQualifierAliases

open AbiLean.MemberPointerReferenceAliases (Spelling)
open AbiLean.MemberPointerQualifierAliases (Observation)

inductive Transport where
  | pointer
  | lvalue
  | rvalue
  | value

def Transport.spelling : Transport → String
  | .pointer => "*"
  | .lvalue => "&"
  | .rvalue => "&&"
  | .value => ""

-- The first bit selects the member type. The second qualifies the pointer value.
abbrev State := Bool × Bool
abbrev Release := State × Spelling
abbrev Scenario := Release × Release
abbrev Key := State × State

def states : List State := [(false, false), (false, true), (true, false), (true, true)]
def keys : List Key := states.flatMap fun before => states.map (before, ·)

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨⟨oldReceiver, oldPointer⟩, ⟨newReceiver, newPointer⟩⟩ := key
  cases oldReceiver <;> cases oldPointer <;> cases newReceiver <;> cases newPointer <;> decide

def spellingReleases (state : State) : List Release :=
  [(state, .parameterAlias), (state, .memberPointerAlias), (state, .direct)]

def reference : List Scenario := keys.flatMap fun (left, right) =>
  (spellingReleases left).flatMap fun before => (spellingReleases right).map (before, ·)

def representative (key : Key) : Scenario := ((key.1, .parameterAlias), (key.2, .parameterAlias))
def compact : List Scenario := keys.map representative
def typesKey (row : Scenario) : Key := (row.1.1, row.2.1)

set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 144 := by decide
theorem compact_size : compact.length = 16 := by decide
set_option maxRecDepth 4096 in
theorem reference_nodup : reference.Nodup := by decide

theorem reference_complete (row : Scenario) : row ∈ reference := by
  obtain ⟨⟨⟨r₁, p₁⟩, s₁⟩, ⟨⟨r₂, p₂⟩, s₂⟩⟩ := row
  cases r₁ <;> cases p₁ <;> cases r₂ <;> cases p₂ <;> cases s₁ <;> cases s₂ <;> decide

def parameterType (transport : Transport) (state : State) : String :=
  "int (api::D::*" ++ (if state.2 then "const " else "") ++ transport.spelling ++ ")(int)" ++
    (if state.1 then " const" else "")

def endpointTypes (transport : Transport) (key : Key) : String × String :=
  (parameterType transport key.1, parameterType transport key.2)

theorem reference_categories_have_distinct_types (left right : State) :
    parameterType .lvalue left ≠ parameterType .rvalue right := by
  obtain ⟨r₁, p₁⟩ := left
  obtain ⟨r₂, p₂⟩ := right
  cases r₁ <;> cases p₁ <;> cases r₂ <;> cases p₂ <;> decide

def observeKeyWith (spelling : State → String) (key : Key) : Observation :=
  let (before, after) := (spelling key.1, spelling key.2)
  if key.1.1 != key.2.1 then
    ⟨before, after, "BREAKING",
      [["FUNC_PARAMS_CHANGED", "read_slot", before, after]], false, false, []⟩
  else if key.1.2 == key.2.2 then
    ⟨before, after, "NO_CHANGE", [], true, true, [23]⟩
  else if key.1.2 then
    ⟨before, after, "API_BREAK",
      [["PARAM_POINTEE_QUALIFIER_CHANGED", "read_slot", before, after]], false, false, [23]⟩
  else
    ⟨before, after, "COMPATIBLE_WITH_RISK",
      [["PARAM_POINTEE_QUALIFIER_ADDED", "read_slot", before, after]], false, true, [23]⟩

def observeKey (transport : Transport) (key : Key) : Observation :=
  observeKeyWith (parameterType transport) key

def observe (transport : Transport) (row : Scenario) : Observation :=
  observeKey transport (typesKey row)

theorem compaction_preserves_observation (transport : Transport) (row : Scenario) :
    ∃ kept ∈ compact, observe transport kept = observe transport row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem receiver_edit_rejects_both_source_clients (transport : Transport) (row : Scenario)
    (different : row.1.1.1 ≠ row.2.1.1) :
    (observe transport row).typedClientAccepts = false ∧
      (observe transport row).directClientAccepts = false := by
  simp [observe, observeKey, observeKeyWith, typesKey, different]

theorem frozen_client_runs_for_same_receiver (transport : Transport) (row : Scenario) :
    (observe transport row).frozenClient = (if row.1.1.1 == row.2.1.1 then [23] else []) := by
  obtain ⟨⟨⟨r₁, p₁⟩, _⟩, ⟨⟨r₂, p₂⟩, _⟩⟩ := row
  cases r₁ <;> cases p₁ <;> cases r₂ <;> cases p₂ <;> rfl

private theorem parameter_type_separates (transport : Transport) (a b : State)
    (same : parameterType transport a = parameterType transport b) : a = b := by
  obtain ⟨r₁, p₁⟩ := a
  obtain ⟨r₂, p₂⟩ := b
  cases transport <;> cases r₁ <;> cases p₁ <;> cases r₂ <;> cases p₂ <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs_of_injective_type (spelling : State → String)
    (separates : ∀ a b, spelling a = spelling b → a = b) (schedule : List Scenario)
    (covers : ∀ row : Scenario, (spelling row.1.1, spelling row.2.1) ∈
      schedule.map (fun kept => (spelling kept.1.1, spelling kept.2.1))) :
    16 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 16 := by decide
  have observedKeys : keys ⊆ schedule.map typesKey := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    have equal : typesKey kept = key := Prod.ext
      (separates _ _ (congrArg Prod.fst same))
      (separates _ _ (congrArg Prod.snd same))
    exact List.mem_map.mpr ⟨kept, included, equal⟩
  simpa [size] using AbiLean.PackIndexing.required_length keys (schedule.map typesKey)
    distinct observedKeys

theorem minimum_exact_pairs (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario, endpointTypes transport (typesKey row) ∈
      schedule.map (endpointTypes transport ∘ typesKey)) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType transport)
    (parameter_type_separates transport) schedule covers

end AbiLean.MemberMethodPointerQualifierAliases
