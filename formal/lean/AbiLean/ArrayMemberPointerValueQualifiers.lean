import AbiLean.UnknownArrayMemberPointerReference

namespace AbiLean.ArrayMemberPointerValueQualifiers

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type observeKeyWith)
open AbiLean.UnknownArrayMemberPointerReference (Compiler)

-- The first bit selects an unknown outer bound. The second qualifies the array element.
def parameterType (state : State) : String :=
  (if state.2 then "const " else "") ++ "element::Record (api::D::*)" ++
    (if state.1 then "[][3]" else "[2][3]")

def boundEditAcceptsDirectCall (compiler : Compiler) (cxx20 : Bool) (key : Key) : Bool :=
  !key.1.1 && (!key.1.2 || key.2.2) && match compiler with
    | .gcc => true
    | .clang => cxx20

def observeKey (compiler : Compiler) (cxx20 : Bool) (key : Key) : Observation :=
  let base := observeKeyWith parameterType key
  if key.1.1 != key.2.1 then
    { base with directClientAccepts := boundEditAcceptsDirectCall compiler cxx20 key }
  else
    { base with frozenClient :=
        if key.1 == key.2 then (if !cxx20 && key.1.1 then [0] else [23]) else [] }

def observe (compiler : Compiler) (cxx20 : Bool) (row : Scenario) : Observation :=
  observeKey compiler cxx20 (typesKey row)

theorem compaction_preserves_observation (compiler : Compiler) (cxx20 : Bool)
    (row : Scenario) :
    ∃ kept ∈ compact, observe compiler cxx20 kept = observe compiler cxx20 row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem compilers_differ_on_cxx17_bound_conversion :
    (observeKey .gcc false ((false, false), (true, true))).directClientAccepts ≠
    (observeKey .clang false ((false, false), (true, true))).directClientAccepts := by decide

theorem compiler_profiles_coincide_from_cxx20 (row : Scenario) :
    observe .gcc true row = observe .clang true row := rfl

theorem changing_type_omits_frozen_call (compiler : Compiler) (cxx20 : Bool)
    (key : Key) (different : key.1 ≠ key.2) :
    (observeKey compiler cxx20 key).frozenClient = [] := by
  by_cases bound : key.1.1 = key.2.1
  · simp [observeKey, bound, different]
  · simp [observeKey, observeKeyWith, bound]

private theorem parameter_type_separates (a b : State)
    (same : parameterType a = parameterType b) : a = b := by
  obtain ⟨aBound, aConst⟩ := a
  obtain ⟨bBound, bConst⟩ := b
  cases aBound <;> cases aConst <;> cases bBound <;> cases bConst <;>
    simp_all [parameterType]

theorem minimum_exact_pairs (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType row.1.1, parameterType row.2.1) ∈
        schedule.map (fun kept => (parameterType kept.1.1, parameterType kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type parameterType parameter_type_separates schedule covers

end AbiLean.ArrayMemberPointerValueQualifiers
