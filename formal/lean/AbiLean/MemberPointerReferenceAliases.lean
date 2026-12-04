import AbiLean.PackIndexArrayReturns

namespace AbiLean.MemberPointerReferenceAliases

/- The element type and the state of the method and array controls reuse the
   two-axis schedule. Three spellings share the same semantic types. -/
open AbiLean.PackIndexArrayReturns

inductive Spelling where
  | parameterAlias | memberPointerAlias | direct
  deriving DecidableEq

abbrev Release := State × Spelling
abbrev Scenario := Release × Release

def layout (row : Scenario) : Key := (row.1.1, row.2.1)

def representative (key : Key) : Scenario :=
  ((key.1, .parameterAlias), (key.2, .parameterAlias))

def spellings (state : State) : List Release :=
  [(state, .parameterAlias), (state, .memberPointerAlias), (state, .direct)]

def reference : List Scenario := keys.flatMap fun (old, new) =>
  (spellings old).flatMap fun before => (spellings new).map (before, ·)

def compact : List Scenario := keys.map representative

theorem reference_size : reference.length = 144 := by
  simp [reference, keys, states, spellings]

theorem compact_size : compact.length = 16 := by decide

theorem reference_covers (row : Scenario) : row ∈ reference := by
  obtain ⟨⟨old, oldSpelling⟩, ⟨new, newSpelling⟩⟩ := row
  cases oldSpelling <;> cases newSpelling <;>
    exact List.mem_flatMap.mpr ⟨(old, new), keys_complete (old, new), by simp [spellings]⟩

def boundShape (state : State) : String :=
  (if state.1 then "[2]" else "[]") ++ (if state.2 then "[3]" else "")

def namedMethodLeaves (state : State) : String × String :=
  (if state.1 then "control::Record" else "element::Record",
   if state.2 then "control::Code" else "element::Code")

def namedMethodEdits (key : Key) : Bool × Bool :=
  let before := namedMethodLeaves key.1
  let after := namedMethodLeaves key.2
  (before.1 != after.1, before.2 != after.2)

theorem named_method_edit_pairs (result argument : Bool) :
    ∃ key ∈ keys, namedMethodEdits key = (result, argument) := by
  exact ⟨((false, false), (result, argument)),
    keys_complete _, by cases result <;> cases argument <;> decide⟩

def innerArgumentType : State → String
  | (false, false) => "const element::Record *"
  | (false, true) => "const element::Record &"
  | (true, false) => "const element::Record &&"
  | (true, true) => "element::Record"

def innerArgumentPair (key : Key) : String × String :=
  (innerArgumentType key.1, innerArgumentType key.2)

def innerResultType (state : State) : String :=
  "const " ++ (namedMethodLeaves state).1 ++ (if state.2 then " &&" else " *")

def innerResultPair (key : Key) : String × String :=
  (innerResultType key.1, innerResultType key.2)

def callbackType (state : State) : String :=
  "int (*)(" ++ (if state.1 then "long" else "int") ++ ", bool, const element::Record &)" ++
    (if state.2 then " noexcept" else "")

def callbackPair (key : Key) : String × String :=
  (callbackType key.1, callbackType key.2)

def callbackFactoryType (state : State) : String :=
  "int (*(api::D::*const &)(int (*)(int) noexcept) const & noexcept)" ++
    "(const element::Record &, " ++ (if state.1 then "long)" else "int)") ++
    (if state.2 then " noexcept" else "")

def callbackFactoryPair (key : Key) : String × String :=
  (callbackFactoryType key.1, callbackFactoryType key.2)

def callbackReferenceFactoryType (state : State) : String :=
  "int (" ++ (if state.1 then "&&" else "&") ++
    "(api::D::*const &)() const & noexcept)(const element::Record &, int)" ++
    (if state.2 then " noexcept" else "")

def callbackReferenceFactoryPair (key : Key) : String × String :=
  (callbackReferenceFactoryType key.1, callbackReferenceFactoryType key.2)

def callbackReferenceResult (state : State) : Nat :=
  if state.2 then 116 else 135

theorem callback_reference_result_ignores_category (nonthrowing : Bool) :
    callbackReferenceResult (false, nonthrowing) =
      callbackReferenceResult (true, nonthrowing) := rfl

def callbackReferenceArgumentType (state : State) : String :=
  "int (api::D::*const &)(int, int (" ++ (if state.1 then "&&" else "&") ++
    ")(const element::Record &, int)" ++ (if state.2 then " noexcept" else "") ++
    ", int) const & noexcept"

def callbackReferenceArgumentPair (key : Key) : String × String :=
  (callbackReferenceArgumentType key.1, callbackReferenceArgumentType key.2)

def callbackReferenceArgumentResult (state : State) : Nat :=
  if state.2 then 83 else 112

theorem callback_reference_argument_result_ignores_category (nonthrowing : Bool) :
    callbackReferenceArgumentResult (false, nonthrowing) =
      callbackReferenceArgumentResult (true, nonthrowing) := rfl

def callbackTransportType (state : State) : String :=
  "int (api::D::*" ++ (if state.1 then "const &" else "") ++
    ")(int, int (&)(const element::Record &, int)" ++
    (if state.2 then " noexcept" else "") ++ ", int) const & noexcept"

def callbackTransportPair (key : Key) : String × String :=
  (callbackTransportType key.1, callbackTransportType key.2)

def namedArrayValueType (state : State) : String :=
  "const " ++ (if state.1 then "control" else "element") ++ "::Record (api::D::*)" ++
    (if state.2 then "[3]" else "[2]")

def namedArrayValuePair (key : Key) : String × String :=
  (namedArrayValueType key.1, namedArrayValueType key.2)

def namedArrayMarker (state : State) : Nat :=
  if state.1 then (if state.2 then 43 else 31) else (if state.2 then 41 else 23)

def namedScalarValueType (state : State) : String :=
  "const " ++ (if state.1 then "control" else "element") ++ "::Record " ++
    (if state.2 then "control" else "api") ++ "::D::*"

def namedScalarValuePair (key : Key) : String × String :=
  (namedScalarValueType key.1, namedScalarValueType key.2)

def namedScalarValueMarker (state : State) : Nat :=
  if state.1 then (if state.2 then 53 else 31) else (if state.2 then 47 else 23)

def indirectScalarType (state : State) : String :=
  namedScalarValueType state ++ "const *"

def indirectScalarPair (key : Key) : String × String :=
  (indirectScalarType key.1, indirectScalarType key.2)

theorem inner_argument_type_separates (a b : State)
    (same : innerArgumentType a = innerArgumentType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [innerArgumentType]

theorem inner_result_type_separates (a b : State)
    (same : innerResultType a = innerResultType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [innerResultType, namedMethodLeaves]

theorem callback_type_separates (a b : State)
    (same : callbackType a = callbackType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [callbackType]

theorem callback_factory_type_separates (a b : State)
    (same : callbackFactoryType a = callbackFactoryType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [callbackFactoryType]

theorem callback_reference_factory_type_separates (a b : State)
    (same : callbackReferenceFactoryType a = callbackReferenceFactoryType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [callbackReferenceFactoryType]

theorem callback_reference_argument_type_separates (a b : State)
    (same : callbackReferenceArgumentType a = callbackReferenceArgumentType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [callbackReferenceArgumentType]

theorem callback_transport_type_separates (a b : State)
    (same : callbackTransportType a = callbackTransportType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [callbackTransportType]

theorem named_array_value_type_separates (a b : State)
    (same : namedArrayValueType a = namedArrayValueType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [namedArrayValueType]

theorem named_scalar_value_type_separates (a b : State)
    (same : namedScalarValueType a = namedScalarValueType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [namedScalarValueType]

theorem indirect_scalar_type_separates (a b : State)
    (same : indirectScalarType a = indirectScalarType b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;>
    simp_all [indirectScalarType, namedScalarValueType]

def parameters (state : State) : List String :=
  let bound := "int (api::D::*const &)" ++ boundShape state
  let elements := if state.1 then "control" else "element"
  let extent := if state.2 then "[3]" else "[2]"
  let namedRecord := "const " ++ elements ++ "::Record (api::D::*const &)" ++ extent
  let namedCode := elements ++ "::Code (api::D::*&&)" ++ extent
  let (result, argument) := namedMethodLeaves state
  let namedScalar := "const " ++ result ++ " api::D::*const &"
  let namedMethod := result ++ " (api::D::*const &)(int, " ++ argument ++
    ", element::Record) const & noexcept"
  let innerArgument := "const element::Record &(api::D::*const &)(" ++
    innerArgumentType state ++ ") const & noexcept"
  let innerResult := innerResultType state ++
    "(api::D::*&&)(const element::Record &) const & noexcept"
  let callback := "int (api::D::*const &)(int, " ++ callbackType state ++ ", int) const & noexcept"
  if state.2 then
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (control::D::*const &)(int) const", "int api::D::*&&",
      "int (api::D::*&&)() const && noexcept",
      if state.1 then "long (api::D::*const &)[3]" else "int (api::D::*const &)[3]",
      "int (api::D::*&&)[3][2]", "int (api::D::*const &)[2][3]",
      "int (control::D::*&)[2]", bound, namedRecord, namedCode, namedScalar, namedMethod,
      innerArgument, innerResult, callback, callbackFactoryType state,
      callbackReferenceFactoryType state, callbackReferenceArgumentType state,
      callbackTransportType state, namedArrayValueType state, namedScalarValueType state,
      indirectScalarType state]
  else
    [if state.1 then "long api::D::*const &" else "int api::D::*const &",
      "int (api::D::*const &)(int) const", "int api::D::*&", "int (api::D::*&&)() const &",
      if state.1 then "long (api::D::*const &)[2]" else "int (api::D::*const &)[2]",
      "int (api::D::*&&)[2][3]", "int (api::D::*const &)[6]", "int (api::D::*&)[2]", bound,
      namedRecord, namedCode, namedScalar, namedMethod, innerArgument, innerResult, callback,
      callbackFactoryType state, callbackReferenceFactoryType state, callbackReferenceArgumentType state,
      callbackTransportType state, namedArrayValueType state, namedScalarValueType state,
      indirectScalarType state]

def names : List String :=
  ["read_field", "invoke_owner", "read_category", "invoke_exception",
    "read_array", "read_matrix", "read_rank", "read_array_owner", "read_bound",
    "read_named_record", "read_named_enum", "read_named_scalar", "invoke_named",
    "invoke_inner_argument", "invoke_inner_result", "invoke_callback", "invoke_callback_factory",
    "invoke_callback_reference", "invoke_callback_reference_argument", "invoke_callback_transport",
    "read_named_array_value", "read_named_scalar_value", "read_named_scalar_indirect"]

/- The C++17 profile passes a null pointer in the bound control. C++20 and later
   use a pointer to the matching member, including the unknown-bound form. -/
def projected (useMember : Bool) (key : Key) :
    List String × List String × List String × Option (List Nat) :=
  let before := parameters key.1
  let after := parameters key.2
  let changed := ((List.zip names (List.zip before after)).filter
    (fun (_, old, new) => old != new)).map Prod.fst
  let client := if before == after then
    some [if key.1.1 then 37 else 23, if key.1.2 then 31 else 23, 23, 23,
      if key.1.2 then 37 else 23, if key.1.2 then 31 else 37, 41,
      if key.1.2 then 31 else 23,
      if useMember then (if key.1.2 then 41 else 23) else 0,
      namedArrayMarker key.1,
      if key.1.2 then 41 else 23,
      if key.1.1 then 31 else 23,
      41,
      if !key.1.1 && !key.1.2 then 34 else 23,
      if key.1.1 then 31 else 23,
      if key.1.1 then (if key.1.2 then 68 else 89) else (if key.1.2 then 44 else 77),
      if key.1.1 then (if key.1.2 then 128 else 130) else (if key.1.2 then 116 else 118),
      callbackReferenceResult key.1, callbackReferenceArgumentResult key.1,
      callbackReferenceArgumentResult key.1, namedArrayMarker key.1,
      namedScalarValueMarker key.1, namedScalarValueMarker key.1]
    else none
  (before, after, changed, client)

def observe (useMember : Bool) (row : Scenario) := projected useMember (layout row)

theorem compaction_preserves_key (row : Scenario) :
    ∃ kept ∈ compact, layout kept = layout row :=
  ⟨representative (layout row),
    List.mem_map_of_mem representative (keys_complete (layout row)), rfl⟩

theorem compaction_preserves_observation (useMember : Bool) (row : Scenario) :
    ∃ kept ∈ compact, observe useMember kept = observe useMember row := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg (projected useMember) same⟩

theorem compaction_preserves_inner_types (row : Scenario) :
    ∃ kept ∈ compact,
      innerArgumentPair (layout kept) = innerArgumentPair (layout row) ∧
      innerResultPair (layout kept) = innerResultPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg innerArgumentPair same, congrArg innerResultPair same⟩

theorem compaction_preserves_callback_types (row : Scenario) :
    ∃ kept ∈ compact, callbackPair (layout kept) = callbackPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg callbackPair same⟩

theorem compaction_preserves_callback_factory_types (row : Scenario) :
    ∃ kept ∈ compact, callbackFactoryPair (layout kept) = callbackFactoryPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg callbackFactoryPair same⟩

theorem compaction_preserves_callback_reference_factory_types (row : Scenario) :
    ∃ kept ∈ compact,
      callbackReferenceFactoryPair (layout kept) = callbackReferenceFactoryPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg callbackReferenceFactoryPair same⟩

theorem compaction_preserves_callback_reference_argument_types (row : Scenario) :
    ∃ kept ∈ compact,
      callbackReferenceArgumentPair (layout kept) = callbackReferenceArgumentPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg callbackReferenceArgumentPair same⟩

theorem compaction_preserves_callback_transport_types (row : Scenario) :
    ∃ kept ∈ compact,
      callbackTransportPair (layout kept) = callbackTransportPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg callbackTransportPair same⟩

theorem compaction_preserves_named_array_value_types (row : Scenario) :
    ∃ kept ∈ compact,
      namedArrayValuePair (layout kept) = namedArrayValuePair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg namedArrayValuePair same⟩

theorem compaction_preserves_named_scalar_value_types (row : Scenario) :
    ∃ kept ∈ compact,
      namedScalarValuePair (layout kept) = namedScalarValuePair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg namedScalarValuePair same⟩

theorem compaction_preserves_indirect_scalar_types (row : Scenario) :
    ∃ kept ∈ compact,
      indirectScalarPair (layout kept) = indirectScalarPair (layout row) := by
  obtain ⟨kept, included, same⟩ := compaction_preserves_key row
  exact ⟨kept, included, congrArg indirectScalarPair same⟩

theorem parameters_separate (a b : State) (same : parameters a = parameters b) : a = b := by
  obtain ⟨af, am⟩ := a
  obtain ⟨bf, bm⟩ := b
  cases af <;> cases am <;> cases bf <;> cases bm <;> simp_all [parameters]

theorem projection_separates (useMember : Bool) (a b : Key)
    (same : projected useMember a = projected useMember b) : a = b := by
  exact Prod.ext (parameters_separate a.1 b.1 (congrArg Prod.fst same))
    (parameters_separate a.2 b.2 (congrArg (fun projection => projection.2.1) same))

theorem named_method_joint_required (useMember : Bool) (schedule : List Scenario)
    (covers : ∀ row : Scenario, observe useMember row ∈ schedule.map (observe useMember)) :
    ∃ row ∈ schedule, namedMethodEdits (layout row) = (true, true) := by
  obtain ⟨key, _, edits⟩ := named_method_edit_pairs true true
  obtain ⟨row, included, same⟩ := List.mem_map.mp (covers (representative key))
  exact ⟨row, included, (projection_separates useMember (layout row) key same) ▸ edits⟩

private theorem minimum_rows_for {Observation : Type} (observation : Key → Observation)
    (separates : ∀ a b, observation a = observation b → a = b)
    (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      observation (layout row) ∈ schedule.map (observation ∘ layout)) :
    16 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 16 := by decide
  have observedKeys : keys ⊆ schedule.map layout := by
    intro key _
    obtain ⟨kept, included, same⟩ := List.mem_map.mp (covers (representative key))
    exact List.mem_map.mpr ⟨kept, included, separates (layout kept) key same⟩
  simpa [size] using PackIndexing.required_length keys (schedule.map layout) distinct observedKeys

theorem minimum_reference_rows (useMember : Bool) (schedule : List Scenario)
    (covers : ∀ row : Scenario, observe useMember row ∈ schedule.map (observe useMember)) :
    16 ≤ schedule.length :=
  minimum_rows_for (projected useMember) (projection_separates useMember) schedule covers

theorem minimum_inner_argument_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      innerArgumentPair (layout row) ∈ schedule.map (innerArgumentPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for innerArgumentPair (fun a b same =>
    Prod.ext (inner_argument_type_separates a.1 b.1 (congrArg Prod.fst same))
      (inner_argument_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_inner_result_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      innerResultPair (layout row) ∈ schedule.map (innerResultPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for innerResultPair (fun a b same =>
    Prod.ext (inner_result_type_separates a.1 b.1 (congrArg Prod.fst same))
      (inner_result_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_callback_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario, callbackPair (layout row) ∈ schedule.map (callbackPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for callbackPair (fun a b same =>
    Prod.ext (callback_type_separates a.1 b.1 (congrArg Prod.fst same))
      (callback_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_callback_factory_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      callbackFactoryPair (layout row) ∈ schedule.map (callbackFactoryPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for callbackFactoryPair (fun a b same =>
    Prod.ext (callback_factory_type_separates a.1 b.1 (congrArg Prod.fst same))
      (callback_factory_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_callback_reference_factory_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      callbackReferenceFactoryPair (layout row) ∈
        schedule.map (callbackReferenceFactoryPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for callbackReferenceFactoryPair (fun a b same =>
    Prod.ext (callback_reference_factory_type_separates a.1 b.1 (congrArg Prod.fst same))
      (callback_reference_factory_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_callback_reference_argument_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      callbackReferenceArgumentPair (layout row) ∈
        schedule.map (callbackReferenceArgumentPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for callbackReferenceArgumentPair (fun a b same =>
    Prod.ext (callback_reference_argument_type_separates a.1 b.1 (congrArg Prod.fst same))
      (callback_reference_argument_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_callback_transport_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      callbackTransportPair (layout row) ∈ schedule.map (callbackTransportPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for callbackTransportPair (fun a b same =>
    Prod.ext (callback_transport_type_separates a.1 b.1 (congrArg Prod.fst same))
      (callback_transport_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_named_array_value_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      namedArrayValuePair (layout row) ∈ schedule.map (namedArrayValuePair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for namedArrayValuePair (fun a b same =>
    Prod.ext (named_array_value_type_separates a.1 b.1 (congrArg Prod.fst same))
      (named_array_value_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_named_scalar_value_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      namedScalarValuePair (layout row) ∈ schedule.map (namedScalarValuePair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for namedScalarValuePair (fun a b same =>
    Prod.ext (named_scalar_value_type_separates a.1 b.1 (congrArg Prod.fst same))
      (named_scalar_value_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

theorem minimum_indirect_scalar_rows (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      indirectScalarPair (layout row) ∈ schedule.map (indirectScalarPair ∘ layout)) :
    16 ≤ schedule.length :=
  minimum_rows_for indirectScalarPair (fun a b same =>
    Prod.ext (indirect_scalar_type_separates a.1 b.1 (congrArg Prod.fst same))
      (indirect_scalar_type_separates a.2 b.2 (congrArg Prod.snd same))) schedule covers

end AbiLean.MemberPointerReferenceAliases
