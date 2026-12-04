import AbiLean.MemberMethodPointerQualifierAliases

namespace AbiLean.PointerValuedMemberFields

open AbiLean.MemberPointerQualifierAliases (Observation)
open AbiLean.MemberMethodPointerQualifierAliases
  (State Scenario Key Transport compact representative typesKey keys keys_complete
    minimum_exact_pairs_of_injective_type)

inductive Variation where
  | owner
  | depth
  | qualification
  | callback
  | namespacedCallback
  deriving DecidableEq

def parameterType (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (state : State) : String :=
  let pointee := if state.2 then "second" else "first"
  let outer := if constLvalue then "const &" else transport.spelling
  match variation with
  | .owner =>
    pointee ++ "::Item *" ++ (if state.1 then "peer::D::*" else "api::D::*") ++ outer
  | .depth =>
    pointee ++ "::Item *" ++ (if state.1 then "*api::D::*" else "api::D::*") ++ outer
  | .qualification =>
    (if state.2 then "const " else "") ++ "element::Item *" ++
      (if state.1 then "const api::D::*" else "api::D::*") ++ outer
  | .callback =>
    "int (*api::D::*" ++ outer ++ ")(" ++ pointee ++ "::Item)" ++
      (if state.1 then " noexcept" else "")
  | .namespacedCallback =>
    "int (*api::D::*" ++ outer ++ ")(" ++
      (if state.2 then "published::first::Item)" else "first::Item)") ++
      (if state.1 then " noexcept" else "")

-- In the qualification replay the bits describe const on the field pointer
-- and on its pointee. Adding pointee const requires const on the field pointer.
def qualificationConverts (old new : State) : Bool :=
  (!old.1 || new.1) && (!old.2 || new.2) && (old.2 == new.2 || new.1)

def qualificationDirectCall (transport : Transport) (constLvalue : Bool) (key : Key) : Bool :=
  key.1 == key.2 ||
    ((transport.spelling == "" || constLvalue) && qualificationConverts key.1 key.2)

def observeKey (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (key : Key) : Observation :=
  let before := parameterType variation transport constLvalue key.1
  let after := parameterType variation transport constLvalue key.2
  if key.1 == key.2 then
    ⟨before, after, "NO_CHANGE", [], true, true, [23]⟩
  else
    match variation with
    | .qualification =>
      let direct := qualificationDirectCall transport constLvalue key
      let verdict := if direct then "COMPATIBLE_WITH_RISK" else "API_BREAK"
      let kind := if direct then "PARAM_POINTEE_QUALIFIER_ADDED"
        else "PARAM_POINTEE_QUALIFIER_CHANGED"
      ⟨before, after, verdict, [[kind, "read_slot", before, after]], false, direct, []⟩
    | .owner | .depth | .callback | .namespacedCallback =>
      ⟨before, after, "BREAKING",
        [["FUNC_PARAMS_CHANGED", "read_slot", before, after]], false, false, []⟩

def observe (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (row : Scenario) : Observation :=
  observeKey variation transport constLvalue (typesKey row)

theorem compaction_preserves_observation (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (row : Scenario) :
    ∃ kept ∈ compact, observe variation transport constLvalue kept =
      observe variation transport constLvalue row :=
  ⟨representative (typesKey row),
    List.mem_map_of_mem representative (keys_complete (typesKey row)), rfl⟩

def directRepresentative (key : Key) : Scenario := ((key.1, .direct), (key.2, .direct))
def directCompact : List Scenario := keys.map directRepresentative

theorem direct_compaction_preserves_observation (transport : Transport) (row : Scenario) :
    ∃ kept ∈ directCompact, observe .namespacedCallback transport false kept =
      observe .namespacedCallback transport false row :=
  ⟨directRepresentative (typesKey row),
    List.mem_map_of_mem directRepresentative (keys_complete (typesKey row)), rfl⟩

theorem direct_compact_size : directCompact.length = 16 := by decide

theorem changing_type_rejects_function_pointer (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (key : Key) (different : key.1 ≠ key.2) :
    (observeKey variation transport constLvalue key).typedClientAccepts = false := by
  cases variation <;> simp [observeKey, different]

theorem callback_field_edit_rejects_direct_call (transport : Transport)
    (namespaced : Bool) (key : Key) (different : key.1 ≠ key.2) :
    (observeKey (if namespaced then .namespacedCallback else .callback)
      transport false key).directClientAccepts = false := by
  cases namespaced <;> simp [observeKey, different]

theorem mutable_lvalue_rejects_qualification_edit (key : Key) (different : key.1 ≠ key.2) :
    qualificationDirectCall .lvalue false key = false := by
  simp [qualificationDirectCall, Transport.spelling, different]

theorem missing_intermediate_const_blocks_qualification
    (old new : State) (oldMutable : old.2 = false) (newConst : new.2 = true)
    (pointerMutable : new.1 = false) : qualificationConverts old new = false := by
  simp [qualificationConverts, oldMutable, newConst, pointerMutable]

private theorem parameter_type_separates (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (a b : State)
    (same : parameterType variation transport constLvalue a =
      parameterType variation transport constLvalue b) : a = b := by
  obtain ⟨aFirst, aPointee⟩ := a
  obtain ⟨bFirst, bPointee⟩ := b
  cases variation <;> cases transport <;> cases constLvalue <;> cases aFirst <;> cases aPointee <;>
    cases bFirst <;> cases bPointee <;>
    simp_all [parameterType, Transport.spelling]

theorem minimum_exact_pairs (variation : Variation) (transport : Transport)
    (constLvalue : Bool) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType variation transport constLvalue row.1.1,
        parameterType variation transport constLvalue row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType variation transport constLvalue kept.1.1,
            parameterType variation transport constLvalue kept.2.1))) :
    16 ≤ schedule.length :=
  minimum_exact_pairs_of_injective_type (parameterType variation transport constLvalue)
    (parameter_type_separates variation transport constLvalue) schedule covers

-- Each replay holds the lookup route fixed. A shorter schedule for that route
-- would omit an exact type pair, even if it still preserved the verdicts.
theorem direct_schedule_is_minimal (transport : Transport) (schedule : List Scenario)
    (covers : ∀ row : Scenario,
      (parameterType .namespacedCallback transport false row.1.1,
        parameterType .namespacedCallback transport false row.2.1) ∈
        schedule.map (fun kept =>
          (parameterType .namespacedCallback transport false kept.1.1,
            parameterType .namespacedCallback transport false kept.2.1))) :
    directCompact.length ≤ schedule.length := by
  rw [direct_compact_size]
  exact minimum_exact_pairs .namespacedCallback transport false schedule covers

def nearestDepth (bindings : List (Nat × String)) : Nat :=
  bindings.foldr (fun binding nearest => max binding.1 nearest) 0

def nearestBindings (bindings : List (Nat × String)) : List String :=
  (bindings.filter fun binding => binding.1 == nearestDepth bindings).map Prod.snd

theorem farther_binding_preserves_nearest_bindings
    (bindings : List (Nat × String)) (depth : Nat) (name : String)
    (farther : depth < nearestDepth bindings) :
    nearestBindings ((depth, name) :: bindings) = nearestBindings bindings := by
  have rank : nearestDepth ((depth, name) :: bindings) = nearestDepth bindings :=
    Nat.max_eq_right (Nat.le_of_lt farther)
  simp [nearestBindings, rank, Nat.ne_of_lt farther]

def qualifiedBindings (direct : List String) (nominees : List (List String)) : List String :=
  if direct.isEmpty then nominees.flatten else direct

theorem direct_qualified_binding_masks_nominees (name : String)
    (before after : List (List String)) :
    qualifiedBindings [name] before = qualifiedBindings [name] after := rfl

theorem repeated_qualified_nominee_preserves_candidates
    (direct branch : List String) (nominees : List (List String)) (name : String) :
    name ∈ qualifiedBindings direct (branch :: branch :: nominees) ↔
      name ∈ qualifiedBindings direct (branch :: nominees) := by
  cases direct <;> simp [qualifiedBindings, or_assoc]

def functionFindings (findings : List (List String)) : List (List String) :=
  findings.filter fun finding => finding[1]? == some "read_slot"

theorem separate_alias_finding_preserves_function_findings
    (findings : List (List String)) (kind symbol before after : String)
    (separate : symbol ≠ "read_slot") :
    functionFindings ([kind, symbol, before, after] :: findings) =
      functionFindings findings := by
  simp [functionFindings, separate]

inductive ClassMember where
  | absent
  | nonType
  | namedType (identity : String)

def singleBaseMember : List ClassMember → Option String
  | [] => none
  | .absent :: bases => singleBaseMember bases
  | .nonType :: _ => none
  | .namedType identity :: _ => some identity

theorem empty_class_preserves_inherited_member (chain : List ClassMember) :
    singleBaseMember (.absent :: chain) = singleBaseMember chain := rfl

-- A locally declared type and the target of a class using-declaration
-- both end the search before considering any bases.
theorem direct_class_binding_masks_bases (identity : String) (chain : List ClassMember) :
    singleBaseMember (.namedType identity :: chain) = some identity := rfl

theorem direct_non_type_blocks_inherited_member (chain : List ClassMember) :
    singleBaseMember (.nonType :: chain) = none := rfl

-- Each fully resolved branch supplies the declaration that ended its lookup,
-- or an empty list. Qualification is certified only for a unique candidate.
def uniqueClassDeclaration (identity : String) (branches : List (List String)) : Prop :=
  identity ∈ branches.flatten ∧ ∀ candidate ∈ branches.flatten, candidate = identity

theorem empty_base_preserves_class_declaration (identity : String)
    (branches : List (List String)) :
    uniqueClassDeclaration identity ([] :: branches) ↔
      uniqueClassDeclaration identity branches := Iff.rfl

theorem repeated_base_preserves_class_declaration (identity : String)
    (branch : List String) (branches : List (List String)) :
    uniqueClassDeclaration identity (branch :: branch :: branches) ↔
      uniqueClassDeclaration identity (branch :: branches) := by
  simp [uniqueClassDeclaration, or_assoc]

theorem base_order_preserves_class_declaration (identity : String)
    {before after : List (List String)} (order : before.Perm after) :
    uniqueClassDeclaration identity before ↔ uniqueClassDeclaration identity after := by
  simp [uniqueClassDeclaration, List.mem_flatten, order.mem_iff]

theorem different_base_declarations_are_not_unique (branches : List (List String))
    (left right : String) (different : left ≠ right)
    (leftFound : left ∈ branches.flatten) (rightFound : right ∈ branches.flatten) :
    ∀ identity, ¬ uniqueClassDeclaration identity branches := by
  intro identity found
  exact different ((found.2 left leftFound).trans (found.2 right rightFound).symm)

structure BaseLookupCandidate where
  path : List (String × Bool)
  declaration : String

def entersVirtualAncestor (virtualAncestors : List String)
    (path : List (String × Bool)) : Bool :=
  path.any fun edge => edge.2 && virtualAncestors.contains edge.1

def hiddenByVirtualAncestor (virtualAncestors : List String)
    (candidate : BaseLookupCandidate) : Bool :=
  entersVirtualAncestor virtualAncestors candidate.path

def survivingBaseCandidates (virtualAncestors : List String)
    (candidates : List BaseLookupCandidate) : List BaseLookupCandidate :=
  candidates.filter fun candidate => !(hiddenByVirtualAncestor virtualAncestors candidate)

theorem shared_virtual_ancestors_leave_only_the_selected_declaration
    (winner : String) (virtualAncestors : List String) (candidates : List BaseLookupCandidate)
    (covered : ∀ candidate ∈ candidates,
      entersVirtualAncestor virtualAncestors candidate.path = true) :
    uniqueClassDeclaration winner
      ([winner] :: [(survivingBaseCandidates virtualAncestors candidates).map
        BaseLookupCandidate.declaration]) := by
  have empty : survivingBaseCandidates virtualAncestors candidates = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro candidate present
    simp [hiddenByVirtualAncestor, covered candidate present]
  simp [empty, uniqueClassDeclaration]

theorem separate_occurrence_survives_virtual_dominance
    (virtualAncestors : List String) (candidates : List BaseLookupCandidate)
    (candidate : BaseLookupCandidate) (present : candidate ∈ candidates)
    (separate : entersVirtualAncestor virtualAncestors candidate.path = false) :
    candidate ∈ survivingBaseCandidates virtualAncestors candidates := by
  exact List.mem_filter.mpr ⟨present, by simp [hiddenByVirtualAncestor, separate]⟩

theorem shared_occurrence_extends_along_base_path
    (virtualAncestors : List String) (path suffix : List (String × Bool))
    (shared : entersVirtualAncestor virtualAncestors path = true) :
    entersVirtualAncestor virtualAncestors (path ++ suffix) = true := by
  unfold entersVirtualAncestor at shared ⊢
  simp only [List.any_append, shared, Bool.true_or]

theorem same_virtual_ancestor_state_preserves_suffix
    (virtualAncestors : List String) (left right suffix : List (String × Bool))
    (same : entersVirtualAncestor virtualAncestors left =
      entersVirtualAncestor virtualAncestors right) :
    entersVirtualAncestor virtualAncestors (left ++ suffix) =
      entersVirtualAncestor virtualAncestors (right ++ suffix) := by
  unfold entersVirtualAncestor at same ⊢
  simp only [List.any_append, same]

inductive BaseTypeWrapper where
  | alias (spelling : String)
  | cv
  | elaborated
  | parenthesized

inductive BaseTypeEvidence where
  | record (identity : String)
  | wrapped (form : BaseTypeWrapper) (inner : BaseTypeEvidence)
  | instantiatedAlias (arguments : List String) (substituted : BaseTypeEvidence)
  | unresolved

def baseRecordIdentity : BaseTypeEvidence → Option String
  | .record identity => some identity
  | .wrapped _ inner => baseRecordIdentity inner
  | .instantiatedAlias _ substituted => baseRecordIdentity substituted
  | .unresolved => none

theorem base_alias_wrappers_preserve_identity
    (forms : List BaseTypeWrapper) (evidence : BaseTypeEvidence) :
    baseRecordIdentity (forms.foldr BaseTypeEvidence.wrapped evidence) =
      baseRecordIdentity evidence := by
  induction forms with
  | nil => rfl
  | cons form rest ih => exact ih

def lookupClassAliasMember (lookup : String → String → Option String)
    (qualifier : BaseTypeEvidence) (member : String) : Option String :=
  (baseRecordIdentity qualifier).bind (fun identity => lookup identity member)

theorem class_alias_wrappers_preserve_member_lookup
    (lookup : String → String → Option String) (forms : List BaseTypeWrapper)
    (evidence : BaseTypeEvidence) (member : String) :
    lookupClassAliasMember lookup (forms.foldr BaseTypeEvidence.wrapped evidence) member =
      lookupClassAliasMember lookup evidence member := by
  simp only [lookupClassAliasMember, base_alias_wrappers_preserve_identity]

theorem alias_template_lookup_preserves_a_shared_substitution
    (lookup : String → String → Option String) (oldArgs newArgs : List String)
    (oldResult newResult : BaseTypeEvidence) (member : String)
    (same : baseRecordIdentity oldResult = baseRecordIdentity newResult) :
    lookupClassAliasMember lookup (.instantiatedAlias oldArgs oldResult) member =
      lookupClassAliasMember lookup (.instantiatedAlias newArgs newResult) member := by
  simp only [lookupClassAliasMember, baseRecordIdentity, same]

theorem alias_template_without_substitution_has_no_member_lookup
    (lookup : String → String → Option String) (arguments : List String) (member : String) :
    lookupClassAliasMember lookup (.instantiatedAlias arguments .unresolved) member = none := rfl

structure SpecializationDefinition where
  declarationIds : List String
  definedAt : Nat
  memberRecordId : String → Option String

def specializationMemberAt (definition : SpecializationDefinition)
    (identity member : String) (lookupAt : Nat) : Option String :=
  if identity ∈ definition.declarationIds ∧ definition.definedAt < lookupAt then
    definition.memberRecordId member
  else none

theorem linked_specialization_declarations_preserve_member_lookup
    (definition : SpecializationDefinition) (old new member : String) (lookupAt : Nat)
    (oldLinked : old ∈ definition.declarationIds)
    (newLinked : new ∈ definition.declarationIds) :
    specializationMemberAt definition old member lookupAt =
      specializationMemberAt definition new member lookupAt := by
  simp [specializationMemberAt, oldLinked, newLinked]

theorem specialization_members_are_unavailable_before_definition
    (definition : SpecializationDefinition) (identity member : String) (lookupAt : Nat)
    (early : lookupAt ≤ definition.definedAt) :
    specializationMemberAt definition identity member lookupAt = none := by
  simp [specializationMemberAt, Nat.not_lt.mpr early]

theorem specialization_base_entry_preserves_virtual_path_state
    (virtualAncestors : List String) (edge : String × Bool)
    (path : List (String × Bool)) :
    entersVirtualAncestor virtualAncestors (edge :: path) =
      ((edge.2 && virtualAncestors.contains edge.1) ||
        entersVirtualAncestor virtualAncestors path) := rfl

def importedSpecializationMember (selected typed : String)
    (unqualifiedRecord : Option String) : Option String :=
  if selected = typed then unqualifiedRecord else none

theorem equivalent_imports_preserve_the_selected_specialization_member
    (selected old new : String) (member : Option String)
    (oldResolves : selected = old) (newResolves : selected = new) :
    importedSpecializationMember selected old member =
      importedSpecializationMember selected new member := by
  unfold importedSpecializationMember
  rw [if_pos oldResolves, if_pos newResolves]

theorem mismatched_import_does_not_supply_a_specialization_member
    (selected typed : String) (member : Option String) (different : selected ≠ typed) :
    importedSpecializationMember selected typed member = none := by
  simp [importedSpecializationMember, different]

end AbiLean.PointerValuedMemberFields
