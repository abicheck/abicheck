import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.ArrayMemberPointerReferenceQualifiers

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key Transport compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type)

-- The first bit chooses extent 2 or 3. The second qualifies the pointer value.
def parameterType (transport : Transport) (state : State) : String :=
  "const element::Record (api::D::*" ++ (if state.2 then "const " else "") ++
    transport.spelling ++ (if state.1 then ")[3]" else ")[2]")

theorem reference_categories_have_distinct_types (left right : State) :
    parameterType .lvalue left ≠ parameterType .rvalue right := by
  obtain ⟨b₁, p₁⟩ := left
  obtain ⟨b₂, p₂⟩ := right
  cases b₁ <;> cases p₁ <;> cases b₂ <;> cases p₂ <;> decide

def observeKey (transport : Transport) (key : Key) : Observation :=
  let before := parameterType transport key.1
  let after := parameterType transport key.2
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

def observe (transport : Transport) (row : Scenario) : Observation :=
  observeKey transport (typesKey row)

theorem compaction_preserves_observation (transport : Transport) (row : Scenario) :
    ∃ kept ∈ compact, observe transport kept = observe transport row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem bound_edit_rejects_both_source_clients (transport : Transport) (row : Scenario)
    (different : row.1.1.1 ≠ row.2.1.1) :
    (observe transport row).typedClientAccepts = false ∧
      (observe transport row).directClientAccepts = false := by
  simp [observe, observeKey, typesKey, different]

theorem frozen_client_runs_for_same_bound (transport : Transport) (row : Scenario) :
    (observe transport row).frozenClient = (if row.1.1.1 == row.2.1.1 then [23] else []) := by
  obtain ⟨⟨⟨b₁, p₁⟩, _⟩, ⟨⟨b₂, p₂⟩, _⟩⟩ := row
  cases b₁ <;> cases p₁ <;> cases b₂ <;> cases p₂ <;> rfl

private theorem parameter_type_separates (transport : Transport) (a b : State)
    (same : parameterType transport a = parameterType transport b) : a = b := by
  obtain ⟨b₁, p₁⟩ := a
  obtain ⟨b₂, p₂⟩ := b
  cases transport <;> cases b₁ <;> cases p₁ <;> cases b₂ <;> cases p₂ <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType transport row.1.1, parameterType transport row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType transport kept.1.1, parameterType transport kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType transport)
    (parameter_type_separates transport) schedule covers

end AbiLean.ArrayMemberPointerReferenceQualifiers
