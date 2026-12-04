import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.ScalarMemberPointerReferenceQualifiers

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Transport compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type observeKeyWith)

-- The first bit selects the nominal field type. The second qualifies the pointer value.
def parameterType (transport : Transport) (state : State) : String :=
  "const element::" ++ (if state.1 then "Other" else "Record") ++ " api::D::*" ++
    (if state.2 then "const " else "") ++ transport.spelling

def observe (transport : Transport) (row : Scenario) : Observation :=
  observeKeyWith (parameterType transport) (typesKey row)

theorem compaction_preserves_observation (transport : Transport) (row : Scenario) :
    ∃ kept ∈ compact, observe transport kept = observe transport row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem field_type_edit_rejects_both_source_clients (transport : Transport) (row : Scenario)
    (different : row.1.1.1 ≠ row.2.1.1) :
    (observe transport row).typedClientAccepts = false ∧
      (observe transport row).directClientAccepts = false := by
  simp [observe, observeKeyWith, typesKey, different]

theorem reference_categories_have_distinct_types (left right : State) :
    parameterType .lvalue left ≠ parameterType .rvalue right := by
  obtain ⟨a, b⟩ := left
  obtain ⟨c, d⟩ := right
  cases a <;> cases b <;> cases c <;> cases d <;> decide

private theorem parameter_type_separates (transport : Transport) (a b : State)
    (same : parameterType transport a = parameterType transport b) : a = b := by
  obtain ⟨aType, aConst⟩ := a
  obtain ⟨bType, bConst⟩ := b
  cases transport <;> cases aType <;> cases aConst <;> cases bType <;> cases bConst <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType transport row.1.1, parameterType transport row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType transport kept.1.1, parameterType transport kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType transport)
    (parameter_type_separates transport) schedule covers

end AbiLean.ScalarMemberPointerReferenceQualifiers
