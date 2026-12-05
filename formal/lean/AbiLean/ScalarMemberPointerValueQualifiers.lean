import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.ScalarMemberPointerValueQualifiers

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type observeKeyWith)

-- The first bit selects the owning class. The second qualifies the field.
def parameterType (state : State) : String :=
  (if state.2 then "const " else "") ++ "element::Record " ++
    (if state.1 then "peer::D::*" else "api::D::*")

def observeKey (key : Key) : Observation :=
  { observeKeyWith parameterType key with
    frozenClient := if key.1 == key.2 then [23] else [] }

def observe (row : Scenario) : Observation :=
  observeKey (typesKey row)

theorem compaction_preserves_observation (row : Scenario) :
    ∃ kept ∈ compact, observe kept = observe row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem owner_edit_rejects_both_source_clients (key : Key) (different : key.1.1 ≠ key.2.1) :
    (observeKey key).typedClientAccepts = false ∧
      (observeKey key).directClientAccepts = false := by
  simp [observeKey, observeKeyWith, different]

theorem changing_type_omits_frozen_call (key : Key) (different : key.1 ≠ key.2) :
    (observeKey key).frozenClient = [] := by
  simp [observeKey, different]

private theorem parameter_type_separates (a b : State)
    (same : parameterType a = parameterType b) : a = b := by
  obtain ⟨aOwner, aConst⟩ := a
  obtain ⟨bOwner, bConst⟩ := b
  cases aOwner <;> cases aConst <;> cases bOwner <;> cases bConst <;>
    simp_all [parameterType]

theorem minimum_exact_pairs (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType row.1.1, parameterType row.2.1) ∈
        schedule.map (fun kept => (parameterType kept.1.1, parameterType kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type parameterType parameter_type_separates schedule covers

end AbiLean.ScalarMemberPointerValueQualifiers
