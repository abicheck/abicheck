import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.PointerValuedMemberFields

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key Transport compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type)

-- The bits select the owning class and the pointee of the field, respectively.
def parameterType (transport : Transport) (state : State) : String :=
  (if state.2 then "second" else "first") ++ "::Item *" ++
    (if state.1 then "peer::D::*" else "api::D::*") ++ transport.spelling

def observeKey (transport : Transport) (key : Key) : Observation :=
  let before := parameterType transport key.1
  let after := parameterType transport key.2
  if key.1 == key.2 then
    ⟨before, after, "NO_CHANGE", [], true, true, [23]⟩
  else
    ⟨before, after, "BREAKING",
      [["FUNC_PARAMS_CHANGED", "read_slot", before, after]], false, false, []⟩

def observe (transport : Transport) (row : Scenario) : Observation :=
  observeKey transport (typesKey row)

theorem compaction_preserves_observation (transport : Transport) (row : Scenario) :
    ∃ kept ∈ compact, observe transport kept = observe transport row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem changing_type_rejects_both_source_clients (transport : Transport)
    (key : Key) (different : key.1 ≠ key.2) :
    (observeKey transport key).typedClientAccepts = false ∧
      (observeKey transport key).directClientAccepts = false := by
  simp [observeKey, different]

private theorem parameter_type_separates (transport : Transport) (a b : State)
    (same : parameterType transport a = parameterType transport b) : a = b := by
  obtain ⟨aOwner, aPointee⟩ := a
  obtain ⟨bOwner, bPointee⟩ := b
  cases transport <;> cases aOwner <;> cases aPointee <;> cases bOwner <;> cases bPointee <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType transport row.1.1, parameterType transport row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType transport kept.1.1, parameterType transport kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType transport)
    (parameter_type_separates transport) schedule covers

end AbiLean.PointerValuedMemberFields
