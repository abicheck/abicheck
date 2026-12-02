import AbiLean.LambdaBinaryValueEdits
import AbiLean.Fragment

namespace AbiLean.FoldExpandedSubsumption

open LambdaBinaryValueEdits (presence acceptsPack presence_preserves)

def formCount (compound : Bool) : Nat := if compound then 8 else 4
abbrev Form (compound : Bool) := Fin (formCount compound)
abbrev Client := Fin 8
abbrev Resolution := Fin 4
abbrev Outcome := Resolution × Resolution
abbrev Observation (compound : Bool) := Form compound × Form compound × Resolution × Resolution
abbrev Row (compound : Bool) := Form compound × Form compound × Client

private def viable (form : Nat) (pack : List Int) : Bool :=
  if form < 4 then acceptsPack (if form % 2 == 0 then 3 else 5) pack false
  else !(acceptsPack (if form % 2 == 0 then 4 else 2) pack false)

private theorem viable_preserves (form : Nat) (pack representative : List Int)
    (same : presence pack = presence representative) :
    viable form pack = viable form representative := by
  unfold viable
  rw [presence_preserves (if form % 2 == 0 then 3 else 5) false pack representative same,
    presence_preserves (if form % 2 == 0 then 4 else 2) false pack representative same]

/-- Codes represent no viable call, the short overload, the long overload and ambiguity. -/
def resolve {compound : Bool} (baseDisj expanded : Bool) (form : Form compound) (pack : List Int) :
    Resolution :=
  let base := !(acceptsPack (if baseDisj then 2 else 4) pack false)
  let preferred := viable form.val pack
  if base && preferred then
    if expanded && form.val % 4 == (if baseDisj then 1 else 0) then (if form.val < 4 then 2 else 1) else 3
  else if preferred then 2 else if base then 1 else 0

/-- The class codes describe no base concept, both concepts and the base concept alone. -/
def arguments (client : Client) : List Int :=
  LambdaBinaryValueEdits.arguments ⟨client.val * 2, by have := client.isLt; omega⟩

private def clientFor (absent strict baseOnly : Bool) : Client :=
  ⟨(if absent then 1 else 0) + (if strict then 2 else 0) + (if baseOnly then 4 else 0),
    by cases absent <;> cases strict <;> cases baseOnly <;> decide⟩

private theorem client_presence (absent strict baseOnly : Bool) :
    presence (arguments (clientFor absent strict baseOnly)) = (absent, strict, baseOnly) := by
  cases absent <;> cases strict <;> cases baseOnly <;> decide

/-- The three presence bits jointly preserve both candidates for packs of any length. -/
theorem representative_exists (pack : List Int) :
    ∃ client : Client, ∀ compound baseDisj expanded (form : Form compound),
      resolve baseDisj expanded form pack = resolve baseDisj expanded form (arguments client) := by
  let sig := presence pack
  let client := clientFor sig.1 sig.2.1 sig.2.2
  have same : presence pack = presence (arguments client) := by
    rw [show presence (arguments client) = (sig.1, sig.2.1, sig.2.2)
      from client_presence sig.1 sig.2.1 sig.2.2]
  refine ⟨client, fun _ baseDisj expanded form => ?_⟩
  unfold resolve
  rw [presence_preserves (if baseDisj then 2 else 4) false pack (arguments client) same,
    viable_preserves form.val pack (arguments client) same]

def observePack {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound)
    (pack : List Int) : Observation compound :=
  (old, new, resolve baseDisj expanded old pack, resolve baseDisj expanded new pack)

def observe {compound : Bool} (baseDisj expanded : Bool) (row : Row compound) : Observation compound :=
  let (old, new, client) := row
  observePack baseDisj expanded old new (arguments client)

def outcome {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound) (client : Client) :
    Outcome := (observe baseDisj expanded (old, new, client)).2.2

private def firstClient {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound)
    (key : Outcome) : Option Client :=
  (List.finRange 8).find? (fun client => outcome baseDisj expanded old new client == key)

def witnesses {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound) : List Client :=
  (List.finRange 8).filter fun client =>
    firstClient baseDisj expanded old new (outcome baseDisj expanded old new client) == some client

def canonical (compound baseDisj expanded : Bool) : List (Row compound) :=
  (List.finRange (formCount compound)).flatMap fun old =>
    (List.finRange (formCount compound)).flatMap fun new =>
      (witnesses baseDisj expanded old new).map fun client => (old, new, client)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

private theorem witnesses_cover {compound : Bool} (baseDisj expanded : Bool)
    (old new : Form compound) (client : Client) :
    ∃ w ∈ witnesses baseDisj expanded old new, outcome baseDisj expanded old new w = outcome baseDisj expanded old new client := by
  let key := outcome baseDisj expanded old new client
  have found : (firstClient baseDisj expanded old new key).isSome = true :=
    List.find?_isSome.mpr ⟨client, mem_finRange client, by simp [key]⟩
  cases h : firstClient baseDisj expanded old new key with
  | none => simp [h] at found
  | some w =>
    have matched : (outcome baseDisj expanded old new w == key) = true :=
      List.find?_some (p := fun c => outcome baseDisj expanded old new c == key) h
    have same := beq_iff_eq.mp matched
    refine ⟨w, List.mem_filter.mpr ⟨mem_finRange w, ?_⟩, same⟩
    simp [same, h]

theorem canonical_covers {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound)
    (pack : List Int) :
    observePack baseDisj expanded old new pack ∈ (canonical compound baseDisj expanded).map (observe baseDisj expanded) := by
  obtain ⟨client, equal⟩ := representative_exists pack
  obtain ⟨w, member, same⟩ := witnesses_cover baseDisj expanded old new client
  have present : (old, new, w) ∈ canonical compound baseDisj expanded :=
    List.mem_flatMap_of_mem (mem_finRange old) <|
      List.mem_flatMap_of_mem (mem_finRange new) (List.mem_map_of_mem _ member)
  have h : observe baseDisj expanded (old, new, client) = observePack baseDisj expanded old new pack := by
    simp only [observe, observePack, equal compound baseDisj expanded old, equal compound baseDisj expanded new]
  exact List.mem_map.mpr ⟨_, present, (congrArg (fun k => (old, new, k)) same).trans h⟩

def minimumCount (compound baseDisj : Bool) : Nat :=
  if compound then (if baseDisj then 268 else 276)
  else (if baseDisj then 68 else 76)

set_option maxRecDepth 16384 in
theorem canonical_size (compound baseDisj expanded : Bool) :
    (canonical compound baseDisj expanded).length = (minimumCount compound baseDisj) := by
  cases compound <;> cases baseDisj <;> cases expanded <;> rfl

set_option maxRecDepth 8192 in
set_option maxHeartbeats 5000000 in
private theorem pair_keys_distinct (compound baseDisj expanded : Bool) :
    (List.finRange (formCount compound)).all (fun old =>
      (List.finRange (formCount compound)).all (fun new =>
        decide (((witnesses baseDisj expanded old new).map (outcome baseDisj expanded old new)).Nodup))) = true := by
  cases compound <;> cases baseDisj <;> cases expanded <;> decide

private theorem pair_distinct {compound : Bool} (baseDisj expanded : Bool) (old new : Form compound) :
    ((witnesses baseDisj expanded old new).map (outcome baseDisj expanded old new)).Nodup :=
  of_decide_eq_true
    (List.all_eq_true.mp (List.all_eq_true.mp (pair_keys_distinct compound baseDisj expanded)
      old (mem_finRange old)) new (mem_finRange new))

private theorem canonical_unique (compound baseDisj expanded : Bool) :
    ((canonical compound baseDisj expanded).map (observe baseDisj expanded)).Nodup := by
  have distinct : (List.finRange (formCount compound)).Nodup := by cases compound <;> decide
  simp only [canonical, List.map_flatMap, List.map_map, Function.comp_def]
  apply Fragment.nodup_flatMap distinct
  · intro old _
    apply Fragment.nodup_flatMap distinct
    · intro new _
      have injective : ∀ a b : Outcome, (old, new, a) = (old, new, b) → a = b := by
        intro a b equal
        exact congrArg (fun item : Observation compound => item.2.2) equal
      simpa only [List.map_map, Function.comp_def] using
        Fragment.nodup_map_of_inj injective (pair_distinct baseDisj expanded old new)
    · intro n₁ n₂ key one two
      obtain ⟨_, _, rfl⟩ := List.mem_map.mp one
      obtain ⟨_, _, eq⟩ := List.mem_map.mp two
      exact (congrArg (fun item : Observation compound => item.2.1) eq).symm
  · intro o₁ o₂ key one two
    obtain ⟨_, _, first⟩ := List.mem_flatMap.mp one
    obtain ⟨_, _, second⟩ := List.mem_flatMap.mp two
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp first
    obtain ⟨_, _, eq⟩ := List.mem_map.mp second
    exact (congrArg (fun item : Observation compound => item.1) eq).symm

theorem minimum_rows {compound : Bool} (baseDisj expanded : Bool) (schedule : List (Observation compound))
    (covered : ∀ old new pack, observePack baseDisj expanded old new pack ∈ schedule) :
    (minimumCount compound baseDisj) ≤ schedule.length := by
  have subset : (canonical compound baseDisj expanded).map (observe baseDisj expanded) ⊆ schedule := by
    intro key member
    obtain ⟨⟨old, new, client⟩, _, rfl⟩ := List.mem_map.mp member
    exact covered old new (arguments client)
  simpa [canonical_size] using PackIndexing.required_length
    ((canonical compound baseDisj expanded).map (observe baseDisj expanded)) schedule (canonical_unique compound baseDisj expanded) subset

theorem minimum_clients_for_pair {compound : Bool} (baseDisj expanded : Bool)
    (old new : Form compound) (schedule : List Outcome)
    (covered : ∀ pack, (observePack baseDisj expanded old new pack).2.2 ∈ schedule) :
    (witnesses baseDisj expanded old new).length ≤ schedule.length := by
  have subset : (witnesses baseDisj expanded old new).map (outcome baseDisj expanded old new) ⊆ schedule := by
    intro key member
    obtain ⟨client, _, rfl⟩ := List.mem_map.mp member
    exact covered (arguments client)
  simpa using PackIndexing.required_length
    ((witnesses baseDisj expanded old new).map (outcome baseDisj expanded old new)) schedule (pair_distinct baseDisj expanded old new) subset

def simpleClientsPerPair (baseDisj : Bool) (old new : Form false) : Nat :=
  if old.val % 2 != new.val % 2 then (if baseDisj then 5 else 6)
  else if old.val % 2 == (if baseDisj then 1 else 0) then 3 else 4

set_option maxRecDepth 8192 in
theorem simple_pair_size (baseDisj expanded : Bool) (old new : Form false) :
    (witnesses baseDisj expanded old new).length = simpleClientsPerPair baseDisj old new := by
  have checked : (List.finRange 4).all (fun a => (List.finRange 4).all (fun b =>
    (witnesses (compound := false) baseDisj expanded a b).length == simpleClientsPerPair baseDisj a b))
      = true := by
    cases baseDisj <;> cases expanded <;> decide
  exact beq_iff_eq.mp
    (List.all_eq_true.mp (List.all_eq_true.mp checked old (mem_finRange old)) new (mem_finRange new))

private def compoundPairSizes (baseDisj expanded : Bool) : List Nat :=
  (List.finRange 8).flatMap fun old => (List.finRange 8).map fun new =>
    (witnesses (compound := true) baseDisj expanded old new).length

set_option maxRecDepth 16384 in
theorem compound_pairs_by_minimum (baseDisj expanded : Bool) :
    [2, 3, 4, 5, 6].map (fun n => ((compoundPairSizes baseDisj expanded).filter (· == n)).length)
      = (if baseDisj then [4, 12, 24, 16, 8] else [4, 12, 24, 8, 16]) := by cases baseDisj <;> cases expanded <;> rfl

end AbiLean.FoldExpandedSubsumption
