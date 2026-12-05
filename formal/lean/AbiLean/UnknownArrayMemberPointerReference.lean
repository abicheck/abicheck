import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.UnknownArrayMemberPointerReference

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key Transport compact representative typesKey keys_complete
    minimum_exact_pairs_of_injective_type observeKeyWith)

inductive Compiler where
  | gcc
  | clang

-- The first bit selects an unknown outer bound. The second qualifies the pointer value.
def parameterType (transport : Transport) (state : State) : String :=
  "const element::Record (api::D::*" ++ (if state.2 then "const " else "") ++
    transport.spelling ++ (if state.1 then ")[][3]" else ")[2][3]")

-- The observed source conversion on GCC 14 and Clang 19/22.
def boundEditAcceptsDirectCall (compiler : Compiler) (cxx20 : Bool)
    (transport : Transport) (key : Key) : Bool :=
  !key.1.1 && match compiler with
    | .gcc => !key.1.2 || key.2.2
    | .clang => cxx20 && (transport.spelling == "&&" || key.2.2)

def observeKey (compiler : Compiler) (cxx20 : Bool) (transport : Transport)
    (key : Key) : Observation :=
  let base := observeKeyWith (parameterType transport) key
  if key.1.1 != key.2.1 then
    { base with directClientAccepts := boundEditAcceptsDirectCall compiler cxx20 transport key }
  else if !cxx20 && key.1.1 then
    { base with frozenClient := [0] }
  else
    base

def observe (compiler : Compiler) (cxx20 : Bool) (transport : Transport)
    (row : Scenario) : Observation :=
  observeKey compiler cxx20 transport (typesKey row)

theorem compaction_preserves_observation (compiler : Compiler) (cxx20 : Bool)
    (transport : Transport) (row : Scenario) :
    ∃ kept ∈ compact, observe compiler cxx20 transport kept = observe compiler cxx20 transport row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

theorem compilers_differ_on_mutable_lvalue (cxx20 : Bool) :
    (observeKey .gcc cxx20 .lvalue ((false, false), (true, false))).directClientAccepts ≠
    (observeKey .clang cxx20 .lvalue ((false, false), (true, false))).directClientAccepts := by
  cases cxx20 <;> decide

theorem clang_standards_differ_on_const_lvalue :
    (observeKey .clang false .lvalue ((false, false), (true, true))).directClientAccepts ≠
    (observeKey .clang true .lvalue ((false, false), (true, true))).directClientAccepts := by decide

theorem bound_edit_rejects_old_function_pointer (compiler : Compiler) (cxx20 : Bool)
    (transport : Transport) (key : Key) (different : key.1.1 ≠ key.2.1) :
    (observeKey compiler cxx20 transport key).typedClientAccepts = false := by
  simp [observeKey, observeKeyWith, different]

private theorem parameter_type_separates (transport : Transport) (a b : State)
    (same : parameterType transport a = parameterType transport b) : a = b := by
  obtain ⟨aBound, aConst⟩ := a
  obtain ⟨bBound, bConst⟩ := b
  cases transport <;> cases aBound <;> cases aConst <;> cases bBound <;> cases bConst <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType transport row.1.1, parameterType transport row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType transport kept.1.1, parameterType transport kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType transport)
    (parameter_type_separates transport) schedule covers

end AbiLean.UnknownArrayMemberPointerReference
