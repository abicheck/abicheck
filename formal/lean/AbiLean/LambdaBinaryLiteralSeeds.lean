import AbiLean.LambdaBinaryPack

namespace AbiLean.LambdaBinaryLiteralSeeds

abbrev Form := Fin 8
abbrev Client := Fin 16
abbrev Outcome := Bool × Bool
abbrev Observation := Form × Form × Bool × Bool
abbrev Row := Form × Form × Client

def evaluate (disj raw negated : Bool) (pack : List Bool) (escape : Bool) : Bool :=
  let seed := raw != negated
  escape || (if disj then pack.foldr (· || ·) seed else pack.foldr (· && ·) seed)

/-- Substituting the opposite literal and negating it preserves client acceptance. -/
theorem negation_preserves (disj raw escape : Bool) (pack : List Bool) :
    evaluate disj raw false pack escape = evaluate disj (!raw) true pack escape := by
  cases raw <;> rfl

def acceptsPack (form : Form) (pack : List Bool) (escape : Bool) : Bool :=
  evaluate (form.val >= 4) (form.val % 2 == 1) (form.val / 2 % 2 == 1) pack escape

def arguments (client : Client) : List Bool :=
  LambdaPackConstraints.arguments ⟨client.val / 2, by have := client.isLt; omega⟩

def escapeAt (client : Client) : Bool := client.val % 2 == 1

private def clientFor (all any escape : Bool) : Client :=
  ⟨(if all then if any then 6 else 2 else if any then 4 else 0) +
    (if escape then 1 else 0), by cases all <;> cases any <;> cases escape <;> decide⟩

private theorem client_fields (all any escape : Bool) :
    let client := clientFor all any escape
    (arguments client).all id = all ∧ (arguments client).any id = any ∧ escapeAt client = escape := by
  cases all <;> cases any <;> cases escape <;> decide

/-- The receiver branch and the two pack truth summaries are sufficient at any pack length. -/
theorem representative_exists (pack : List Bool) (escape : Bool) :
    ∃ client : Client, ∀ form, acceptsPack form pack escape =
      acceptsPack form (arguments client) (escapeAt client) := by
  let client := clientFor (pack.all id) (pack.any id) escape
  have fields := client_fields (pack.all id) (pack.any id) escape
  change (arguments client).all id = pack.all id ∧
    (arguments client).any id = pack.any id ∧ escapeAt client = escape at fields
  refine ⟨client, fun form => ?_⟩
  simp [acceptsPack, evaluate, LambdaBinaryPack.foldr_and, LambdaBinaryPack.foldr_or,
    fields.1, fields.2.1, fields.2.2]

def observePack (old new : Form) (pack : List Bool) (escape : Bool) : Observation :=
  (old, new, acceptsPack old pack escape, acceptsPack new pack escape)

def observe (row : Row) : Observation :=
  let (old, new, client) := row
  observePack old new (arguments client) (escapeAt client)

def outcome (old new : Form) (client : Client) : Outcome :=
  (observe (old, new, client)).2.2

def witnesses (old new : Form) : List Client :=
  [(false, false), (false, true), (true, false), (true, true)].filterMap fun key =>
    (List.finRange 16).find? (fun client => outcome old new client == key)

def canonical : List Row :=
  (List.finRange 8).flatMap fun old => (List.finRange 8).flatMap fun new =>
    (witnesses old new).map fun client => (old, new, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

private theorem witnesses_cover (old new : Form) (client : Client) :
    ∃ witness ∈ witnesses old new, outcome old new witness = outcome old new client := by
  let key := outcome old new client
  have key_mem : key ∈ [(false, false), (false, true), (true, false), (true, true)] := by
    obtain ⟨a, b⟩ := key
    cases a <;> cases b <;> decide
  let matchesKey := fun w => outcome old new w == key
  have found : ((List.finRange 16).find? matchesKey).isSome = true :=
    List.find?_isSome.mpr ⟨client, mem_finRange client, by simp [matchesKey, key]⟩
  cases h : (List.finRange 16).find? matchesKey with
  | none => simp [h] at found
  | some witness =>
    have same : matchesKey witness = true := List.find?_some h
    exact ⟨witness, List.mem_filterMap.mpr ⟨key, key_mem, h⟩, beq_iff_eq.mp same⟩

theorem canonical_covers (old new : Form) (pack : List Bool) (escape : Bool) :
    observePack old new pack escape ∈ canonical.map observe := by
  obtain ⟨client, equal⟩ := representative_exists pack escape
  obtain ⟨w, member, same⟩ := witnesses_cover old new client
  have present : (old, new, w) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  have h : observe (old, new, client) = observePack old new pack escape := by
    simp only [observe, observePack, equal old, equal new]
  exact List.mem_map.mpr ⟨_, present, (congrArg (fun k => (old, new, k)) same).trans h⟩

set_option maxRecDepth 8192 in
theorem canonical_size : canonical.length = 156 := rfl

set_option maxRecDepth 8192 in
set_option maxHeartbeats 5000000 in
theorem minimum_rows (schedule : List Observation)
    (covered : ∀ old new pack escape, observePack old new pack escape ∈ schedule) :
    156 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule := by
    intro key member
    obtain ⟨⟨old, new, client⟩, _, rfl⟩ := List.mem_map.mp member
    exact covered old new (arguments client) (escapeAt client)
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) schedule unique subset

set_option maxRecDepth 8192 in
set_option maxHeartbeats 3000000 in
private theorem pair_keys_distinct :
    (List.finRange 8).all (fun old => (List.finRange 8).all (fun new =>
      decide (((witnesses old new).map (outcome old new)).Nodup))) = true := by decide

theorem minimum_clients_for_pair (old new : Form) (schedule : List Outcome)
    (covered : ∀ pack escape, (observePack old new pack escape).2.2 ∈ schedule) :
    (witnesses old new).length ≤ schedule.length := by
  have unique : ((witnesses old new).map (outcome old new)).Nodup :=
    of_decide_eq_true
      (List.all_eq_true.mp (List.all_eq_true.mp pair_keys_distinct old (mem_finRange old))
        new (mem_finRange new))
  have subset : (witnesses old new).map (outcome old new) ⊆ schedule := by
    intro key member
    obtain ⟨client, _, rfl⟩ := List.mem_map.mp member
    exact covered (arguments client) (escapeAt client)
  simpa using PackIndexing.required_length
    ((witnesses old new).map (outcome old new)) schedule unique subset

private def pairSizes : List Nat :=
  (List.finRange 8).flatMap fun old => (List.finRange 8).map fun new =>
    (witnesses old new).length

set_option maxRecDepth 8192 in
theorem pairs_by_minimum : [1, 2, 3, 4].map (fun n => (pairSizes.filter (· == n)).length)
    = [4, 36, 16, 8] := rfl

end AbiLean.LambdaBinaryLiteralSeeds
